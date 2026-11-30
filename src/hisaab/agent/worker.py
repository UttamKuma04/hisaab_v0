"""The LiveKit worker: one call per job, either a worker's daily log or a contractor reminder.

    uv run hisaab-agent console   # talk to it from this laptop's mic and speaker (daily log)
    uv run hisaab-agent dev       # register with LiveKit Cloud for SIP or web calls

A job with no metadata is a daily log (inbound). A job dispatched by reminder/dispatch.py
carries {"flow": "reminder", ...} and calls the contractor.
"""

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import AsyncExitStack
from datetime import UTC, date, datetime
from typing import Any, Protocol

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from livekit import api, rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    StopResponse,
    cli,
    llm,
)
from livekit.agents.metrics import EOUMetrics, TTSMetrics
from livekit.agents.voice import MetricsCollectedEvent, SpeechHandle, room_io
from livekit.agents.voice.room_io.types import NoiseCancellationParams
from livekit.plugins import noise_cancellation, sarvam

from hisaab.agent.aftercall import after_call, after_reminder
from hisaab.agent.call import DailyLogCall, Reply
from hisaab.agent.voice import build_stt, build_tts
from hisaab.domain.models import EventType
from hisaab.ledger.ledger import Ledger, open_ledger
from hisaab.reminder import case
from hisaab.reminder.dispatch import REMINDER_FLOW, place_due
from hisaab.reminder.hear import ResponseReader
from hisaab.reminder.policy import within_window
from hisaab.reminder.script import ReminderCall
from hisaab.settings import Settings, get_settings
from hisaab.understand.decide import Decider
from hisaab.understand.extract import Extractor
from hisaab.understand.verify import Verifier

logger = logging.getLogger("hisaab")
STATE_TOPIC = "hisaab.state"

settings = get_settings()

server = AgentServer(
    ws_url=settings.livekit_url,
    api_key=settings.livekit_api_key.get_secret_value(),
    api_secret=settings.livekit_api_secret.get_secret_value(),
    num_idle_processes=1,
)


class CallScript(Protocol):
    """What both call scripts offer the agent: the words, and how long to listen."""

    @property
    def expects_short_reply(self) -> bool: ...

    async def opening(self) -> Reply: ...

    async def hear(self, text: str) -> Reply: ...

    def snapshot(self) -> dict[str, Any]: ...


class ScriptedAgent(Agent):
    """Speaks what a call script decides; owns no conversation logic of its own."""

    def __init__(
        self,
        script: CallScript,
        stt_engine: sarvam.STTRealtime,
        settings: Settings,
        hang_up: Callable[[], Awaitable[None]],
        publish: Callable[[dict[str, Any]], Coroutine[None, None, None]],
    ) -> None:
        super().__init__(instructions="Hisaab scripted call (no LLM replies).")
        self._publish = publish
        self._publish_tasks: set[asyncio.Task[None]] = set()
        self._script = script
        self._stt = stt_engine
        self._settings = settings
        self._end_call = hang_up
        self._hang_up_task: asyncio.Task[None] | None = None

    async def on_enter(self) -> None:
        self._speak(await self._script.opening())

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        reply = await self._script.hear(new_message.text_content or "")
        self._speak(reply)
        raise StopResponse  # replies come from the call script, not a model

    def _speak(self, reply: Reply) -> None:
        # A free answer is a whole sentence with pauses; a yes/no is one word.
        silence = (
            self._settings.confirm_silence_ms
            if self._script.expects_short_reply
            else self._settings.capture_silence_ms
        )
        self._stt.update_options(vad_min_silence_ms=silence)
        task = asyncio.create_task(self._publish(self._script.snapshot()))
        self._publish_tasks.add(task)
        task.add_done_callback(self._publish_tasks.discard)
        if not reply.text:
            return
        interruptible = reply.interruptible and not reply.end_call
        handle = self.session.say(reply.text, allow_interruptions=interruptible)
        if reply.end_call:
            self._hang_up_task = asyncio.create_task(self._hang_up(handle))

    async def _hang_up(self, handle: SpeechHandle) -> None:
        await handle.wait_for_playout()
        await self._end_call()


class WrapUp:
    """Runs the after-call work exactly once, from whichever end of the call comes first."""

    def __init__(self, work: Callable[[], Coroutine[None, None, None]]) -> None:
        self._work = work
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._work())

    async def wait(self) -> None:
        self.start()
        assert self._task is not None
        await self._task


def log_turn_metrics(event: MetricsCollectedEvent) -> None:
    """Where each turn's time goes: ending the turn, our script, and the voice's first byte."""
    m = event.metrics
    if isinstance(m, EOUMetrics):
        logger.info(
            "turn_timing eou=%.0fms transcript=%.0fms script=%.0fms",
            m.end_of_utterance_delay * 1000,
            m.transcription_delay * 1000,
            m.on_user_turn_completed_delay * 1000,
        )
    elif isinstance(m, TTSMetrics):
        logger.info("tts_timing ttfb=%.0fms label=%s", m.ttfb * 1000, m.label)


def noise_filter(params: NoiseCancellationParams) -> rtc.NoiseCancellationOptions | None:
    """Browser and app callers get LiveKit's voice isolation (BVC). Phone callers get the
    telephony variant only when `telephony_noise_cancellation` is on (see settings.py: with it
    on, the agent heard nothing on a real call)."""
    if params.participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP:
        return noise_cancellation.BVCTelephony() if settings.telephony_noise_cancellation else None
    return noise_cancellation.BVC()


ROOM_OPTIONS = room_io.RoomOptions(
    audio_input=room_io.AudioInputOptions(noise_cancellation=noise_filter)
)


def build_session(stt_engine: sarvam.STTRealtime) -> AgentSession:
    session: AgentSession = AgentSession(
        stt=stt_engine,
        tts=build_tts(settings),
        vad=None,  # Sarvam's server-side VAD ends turns (Sarvam x LiveKit production guide)
        turn_handling={
            "turn_detection": "stt",
            # Sarvam's VAD has already confirmed the silence; this is only a short grace hold.
            "endpointing": {"min_delay": 0.1},
            "interruption": {"min_words": 2},
        },
        aec_warmup_duration=None,
    )
    session.on("metrics_collected", log_turn_metrics)
    return session


async def caller_phone(ctx: JobContext) -> str:
    """The SIP caller's number; the demo number for console and browser calls."""
    if ctx.is_fake_job():  # `console` mode: no room, no participant
        return settings.demo_phone
    participant: rtc.RemoteParticipant = await ctx.wait_for_participant()
    return participant.attributes.get("sip.phoneNumber") or settings.demo_phone


async def run_call(
    ctx: JobContext,
    script: CallScript,
    stt_engine: sarvam.STTRealtime,
    wrap_up_work: Callable[[], Coroutine[None, None, None]],
) -> None:
    """The plumbing both calls share: session, hang-up, and after-call work that always runs."""
    session = build_session(stt_engine)
    wrap_up = WrapUp(wrap_up_work)
    session.on("close", lambda _event: wrap_up.start())  # the call is over, however it ended
    ctx.add_shutdown_callback(wrap_up.wait)  # the job ends only once the after-call is written

    async def publish(state: dict[str, Any]) -> None:
        """The call's state for the browser demo's "heard so far" strip (topic hisaab.state)."""
        if ctx.is_fake_job():
            return
        try:
            await ctx.room.local_participant.send_text(json.dumps(state), topic=STATE_TOPIC)
        except Exception:  # the strip is a nicety; never let it break a call
            logger.warning("state_publish_failed")

    async def hang_up() -> None:
        session.shutdown()
        if not ctx.is_fake_job():
            await ctx.delete_room()  # ends the phone call for everyone on it
        ctx.shutdown(reason="call complete")

    await session.start(
        agent=ScriptedAgent(script, stt_engine, settings, hang_up=hang_up, publish=publish),
        room=ctx.room,
        room_options=ROOM_OPTIONS,
    )


async def daily_log(ctx: JobContext, resources: AsyncExitStack, store: Ledger) -> None:
    stt_engine = build_stt(settings)
    call = DailyLogCall(
        store=store,
        extractor=Extractor(settings),
        decider=Decider(settings),
        phone=await caller_phone(ctx),
        today=date.today(),
    )

    async def wrap_up() -> None:
        async with resources:  # the store closes only after the after-call work is written
            await after_call(call, Verifier(settings), call_id=ctx.job.id)
            if call.requested:  # a reminder the worker just asked for goes out now if allowed
                await place_due(settings, store)

    await run_call(ctx, call, stt_engine, wrap_up)


async def reminder(
    ctx: JobContext, resources: AsyncExitStack, store: Ledger, meta: dict[str, Any]
) -> None:
    worker = await store.worker(meta["worker_id"])
    events = await store.events(meta["worker_id"])
    if worker is None:
        logger.error("reminder_unknown_worker")
        await resources.aclose()
        return
    request = case.request_of(events, meta["reminder_hash"])

    if meta.get("dial"):
        # Both checked again right before dialling, whatever the dispatcher decided.
        phone = request.contractor_phone
        in_hours = within_window(datetime.now(UTC)) or settings.ignores_calling_hours(phone)
        if not in_hours or not settings.may_dial(phone):
            logger.warning("dial_refused")
            await resources.aclose()
            ctx.shutdown(reason="dial refused")
            return
        try:
            await ctx.api.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(
                    sip_trunk_id=settings.sip_outbound_trunk_id,
                    sip_call_to=request.contractor_phone,
                    room_name=ctx.room.name,
                    participant_identity="contractor",
                    wait_until_answered=True,
                )
            )
        except api.SipCallError as error:
            await store.append(
                worker.id,
                EventType.REMINDER_UNANSWERED,
                {
                    "reminder_hash": meta["reminder_hash"],
                    "outcome": "no_pickup",
                    "reason": f"SIP {error.sip_status_code}",
                },
            )
            await resources.aclose()
            ctx.shutdown(reason="contractor did not answer")
            return
    else:
        await ctx.wait_for_participant()  # a simulated contractor joins the room themselves

    stt_engine = build_stt(settings)
    call = ReminderCall(
        store=store,
        reader=ResponseReader(settings),
        decider=Decider(settings),
        worker=worker,
        request=request,
        reminder_hash=meta["reminder_hash"],
        today=date.today(),
    )

    async def wrap_up() -> None:
        async with resources:
            await after_reminder(call, Verifier(settings), call_id=ctx.job.id)

    await run_call(ctx, call, stt_engine, wrap_up)


@server.rtc_session(agent_name=settings.agent_name)
async def entrypoint(ctx: JobContext) -> None:
    meta: dict[str, Any] = json.loads(ctx.job.metadata) if ctx.job.metadata else {}
    resources = AsyncExitStack()
    store = await resources.enter_async_context(open_ledger(settings))
    if meta.get("flow") == REMINDER_FLOW:
        await reminder(ctx, resources, store, meta)
    else:
        await daily_log(ctx, resources, store)


def main() -> None:
    cli.run_app(server)


if __name__ == "__main__":
    main()
