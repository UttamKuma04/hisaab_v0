"""The reminder call to the contractor, as a small state machine with no LiveKit in it.

    opening (fixed: who calls, recorded, what is owed) -> "kab tak denge?"
      promise  -> read back date and amount -> contractor confirms -> noted, goodbye
      dispute / says_paid / refuses -> noted as said, goodbye
      threat   -> recorded, goodbye at once
      unclear  -> ask once more, then goodbye

Every response is written to the worker's chain the moment it is decided, so a dropped call
still leaves the evidence.
"""

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from typing import Protocol

from hisaab.agent.call import DecidesReplies, Reply
from hisaab.domain.models import (
    ContractorResponse,
    EventType,
    ReminderRequest,
    ResponseKind,
    Worker,
)
from hisaab.ledger.ledger import Ledger
from hisaab.speech import reminder_lines as say
from hisaab.speech.days import spoken_day
from hisaab.speech.replies import ReplyKind, is_filler

logger = logging.getLogger(__name__)

# A promise further out than this is not a promise we can hold anyone to; ask again.
LATEST_PROMISE = timedelta(days=90)
MAX_RETRIES = 2  # a contractor is not our user; we don't keep them on the line
# "Haan ji, boliye" after the opening is listening, not answering: re-ask, up to this often.
MAX_FILLERS = 2
# "Kya bol rahe ho?" or small talk: explain or steer back, this many times in all, then goodbye.
MAX_DETOURS = 3


class HearsContractor(Protocol):
    async def hear(self, text: str, today: date, owed: int) -> ContractorResponse: ...


class Stage(StrEnum):
    ASKED = "asked"  # we asked when they will pay
    WHEN = "when"  # they promised without a date; we asked for one
    CONFIRM = "confirm"  # we read their promise back
    DONE = "done"


@dataclass
class ReminderCall:
    store: Ledger
    reader: HearsContractor
    decider: DecidesReplies
    worker: Worker
    request: ReminderRequest
    reminder_hash: str
    today: date
    stage: Stage = Stage.ASKED
    promise: ContractorResponse | None = None
    last_question: str = ""
    retries: int = 0
    fillers: int = 0
    detours: int = 0
    transcript: list[tuple[str, str]] = field(default_factory=list)
    responded: list[tuple[ContractorResponse, str]] = field(default_factory=list)

    @property
    def expects_short_reply(self) -> bool:
        return self.stage in (Stage.CONFIRM, Stage.WHEN)  # a yes/no, or just a date

    def snapshot(self) -> dict[str, object]:
        return {"flow": "reminder", "stage": self.stage.value, "answered": len(self.responded)}

    async def opening(self) -> Reply:
        """The notice, uninterruptible: who calls and that it's recorded must be heard in full.
        Anything said over it is dropped, so a pickup "hello" can't be taken as an answer."""
        notice = say.contractor_opening(self.request, self.worker.name, self.today)
        self._ask(notice)
        self.last_question = say.when_will_you_pay()  # what a retry repeats, not the notice
        return Reply(notice, interruptible=False)

    async def hear(self, text: str) -> Reply:
        text = text.strip()
        self.transcript.append(("contractor", text))
        if not text:
            return await self._retry()
        match self.stage:
            case Stage.ASKED | Stage.WHEN:
                return await self._on_answer(text)
            case Stage.CONFIRM:
                return await self._on_confirm(text)
            case Stage.DONE:
                return Reply("", end_call=True)

    def transcript_text(self) -> str:
        return "\n".join(f"{who.capitalize()}: {line}" for who, line in self.transcript)

    # --- stages ----------------------------------------------------------

    async def _on_answer(self, text: str) -> Reply:
        if is_filler(text) and self.fillers < MAX_FILLERS:
            self.fillers += 1
            return self._ask(self.last_question)
        if self.stage is Stage.WHEN and (day := spoken_day(text, self.today)):
            # They were asked only for a date and named one: no model needed.
            return self._on_promise(
                ContractorResponse(kind=ResponseKind.PROMISE, promised_date=day)
            )
        heard = await self.reader.hear(text, self.today, self.request.owed)
        logger.info("contractor_response", extra={"kind": heard.kind, "stage": self.stage})
        match heard.kind:
            case ResponseKind.THREAT:
                await self._record(heard)
                return self._close(say.goodbye())
            case ResponseKind.PROMISE:
                return self._on_promise(heard)
            case ResponseKind.DISPUTE | ResponseKind.SAYS_PAID | ResponseKind.REFUSES:
                await self._record(heard)
                return self._close(say.disagreement_noted(self.worker.name))
            case ResponseKind.CLARIFY | ResponseKind.OFF_TOPIC:
                return await self._detour(heard.kind)
            case ResponseKind.UNCLEAR:
                return await self._retry()

    def _on_promise(self, heard: ContractorResponse) -> Reply:
        when = heard.promised_date
        unusable = when is not None and not self.today <= when <= self.today + LATEST_PROMISE
        if unusable:
            heard = heard.model_copy(update={"promised_date": None})
        earlier = self.promise or ContractorResponse(kind=ResponseKind.PROMISE)
        merged = heard.model_copy(
            update={
                "promised_date": heard.promised_date or earlier.promised_date,
                # a promise with no figure is a promise of what is owed; the readback checks it
                "amount": heard.amount or earlier.amount or self.request.owed,
            }
        )
        self.promise = merged
        self.retries = 0
        if merged.promised_date is None:
            self.stage = Stage.WHEN
            if when is not None and when < self.today:
                return self._ask(say.date_has_passed())
            if when is not None:
                return self._ask(say.date_too_far())
            return self._ask(say.ask_when())
        self.stage = Stage.CONFIRM
        return self._ask(say.promise_readback(merged, self.today))

    async def _on_confirm(self, text: str) -> Reply:
        assert self.promise is not None
        decision = await self.decider.reply_kind(self.last_question, text)
        if decision.kind is ReplyKind.CONFIRM:
            await self._record(self.promise.model_copy(update={"confirmed_by_contractor": True}))
            return self._close(say.promise_noted(self.worker.name))
        if decision.kind is ReplyKind.CORRECT:
            self.stage = Stage.ASKED
            if len(text.split()) <= 2:
                return self._ask(say.ask_again_when())
            return await self._on_answer(text)  # "nahi, Monday ko" carries the new promise
        return await self._retry()

    # --- helpers ---------------------------------------------------------

    async def _record(self, response: ContractorResponse) -> None:
        event = await self.store.append(
            self.worker.id,
            EventType.CONTRACTOR_RESPONDED,
            {
                "reminder_hash": self.reminder_hash,
                "response": response.model_dump(mode="json"),
                "said": self.transcript_text(),
            },
        )
        self.responded.append((response, event.hash))

    async def _detour(self, kind: ResponseKind) -> Reply:
        """We heard them fine; they asked what this is, or talked about something else."""
        self.detours += 1
        if self.detours > MAX_DETOURS:
            await self._record(self.promise or ContractorResponse(kind=ResponseKind.UNCLEAR))
            return self._close(say.goodbye())
        if kind is ResponseKind.CLARIFY:
            text = say.explain_again(self.request, self.worker.name)
            self._ask(text)
            self.last_question = say.when_will_you_pay()
            return Reply(text)
        text = say.back_to_topic(self.worker.name, self.last_question)
        self.transcript.append(("agent", text))  # last_question stays the real question
        return Reply(text)

    async def _retry(self) -> Reply:
        self.retries += 1
        if self.retries > MAX_RETRIES:
            # A promise heard but never confirmed is still what they said; keep it unconfirmed.
            await self._record(self.promise or ContractorResponse(kind=ResponseKind.UNCLEAR))
            return self._close(say.goodbye())
        text = say.contractor_try_again(self.last_question)
        self.transcript.append(("agent", text))
        return Reply(text)

    def _close(self, text: str) -> Reply:
        self.stage = Stage.DONE
        return self._ask(text, end_call=True)

    def _ask(self, text: str, end_call: bool = False) -> Reply:
        self.last_question = text
        self.transcript.append(("agent", text))
        return Reply(text, end_call=end_call)
