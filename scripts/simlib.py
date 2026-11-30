"""A synthetic person on a real LiveKit call: speaks lines, hears the agent, times the turns.

Used by sim_call.py (a worker logging a day) and sim_reminder.py (a worker asking for a
reminder, then the contractor answering it). Lines are synthesised by Cartesia in a different
voice from the agent's; both sides are printed from LiveKit's transcription stream.
"""

import asyncio
import json
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import numpy as np
from livekit import api, rtc

from hisaab.settings import get_settings

VOICES = {
    "worker": "56e35e2d-6eb6-4226-ab8b-9776515a7094",  # Cartesia "Kavita"
    "contractor": "07bc462a-c644-49f1-baf7-82d5599131be",  # Cartesia "Sindhu"
}
RATE = 24000
FRAME = RATE // 100  # 10 ms frames
AGENT_QUIET_S = 1.5  # the agent counts as done after this much silence
SPEAKING_RMS = 300


@dataclass
class Recorder:
    """Both sides of one call, placed on a shared clock, for the demo film."""

    t0: float = field(default_factory=time.monotonic)
    agent: list[tuple[float, np.ndarray]] = field(default_factory=list)  # (arrival, pcm)
    mine: list[tuple[float, np.ndarray, str]] = field(default_factory=list)  # (start, pcm, text)
    said: list[tuple[float, str, str]] = field(default_factory=list)  # (time, who, text)

    def save(self, stem: Path) -> None:
        """`stem`.wav (both voices, 24 kHz mono) and `stem`.json (who spoke when, and what)."""
        end = max(
            [t - self.t0 for t, _ in self.agent]
            + [s - self.t0 + len(p) / RATE for s, p, _ in self.mine]
            + [0.0]
        )
        mix = np.zeros(int((end + 1) * RATE), dtype=np.float32)
        agent_track = np.zeros_like(mix)
        cursor = 0
        for arrival, pcm in self.agent:  # contiguous unless the stream really paused
            target = max(int((arrival - self.t0) * RATE) - len(pcm), 0)
            if target > cursor + RATE // 5:
                cursor = target
            agent_track[cursor : cursor + len(pcm)] += pcm[: len(agent_track) - cursor]
            cursor += len(pcm)
        mix += agent_track
        for start, pcm, _ in self.mine:
            at = int((start - self.t0) * RATE)
            mix[at : at + len(pcm)] += pcm[: len(mix) - at]
        with wave.open(str(stem.with_suffix(".wav")), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(np.clip(mix, -32768, 32767).astype(np.int16).tobytes())
        stem.with_suffix(".json").write_text(
            json.dumps(
                {
                    "agent_speech": _speech_spans(agent_track),
                    "mine": [
                        {
                            "start": round(s - self.t0, 2),
                            "end": round(s - self.t0 + len(p) / RATE, 2),
                            "text": x,
                        }
                        for s, p, x in self.mine
                    ],
                    "transcripts": [
                        {"at": round(t - self.t0, 2), "who": w, "text": x} for t, w, x in self.said
                    ],
                },
                ensure_ascii=False,
                indent=1,
            )
        )


def _speech_spans(track: np.ndarray, gap_s: float = 0.9) -> list[list[float]]:
    """Where the agent was speaking: 50 ms windows over the threshold, short pauses bridged."""
    win = RATE // 20
    spans: list[list[float]] = []
    for i in range(0, len(track) - win, win):
        if float(np.sqrt(np.mean(track[i : i + win] ** 2))) > SPEAKING_RMS:
            t = i / RATE
            if spans and t - spans[-1][1] <= gap_s:
                spans[-1][1] = round(t + win / RATE, 2)
            else:
                spans.append([round(t, 2), round(t + win / RATE, 2)])
    return spans


def synthesise(text: str, voice: str) -> np.ndarray:
    settings = get_settings()
    response = httpx.post(
        "https://api.cartesia.ai/tts/bytes",
        headers={
            "X-API-Key": settings.cartesia_api_key.get_secret_value(),
            "Cartesia-Version": "2025-04-16",
        },
        json={
            "model_id": settings.tts_model,
            "transcript": text,
            "voice": {"mode": "id", "id": voice},
            "language": "hi",
            "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": RATE},
        },
        timeout=30,
    )
    response.raise_for_status()
    return np.frombuffer(response.content, dtype=np.int16)


class Line:
    """The worker's microphone: silence, except while a line is being spoken."""

    def __init__(self, recorder: Recorder | None = None) -> None:
        # A short queue, so 'finished speaking' is when the audio really left, not when queued.
        self.source = rtc.AudioSource(RATE, 1, queue_size_ms=100)
        self._queue: asyncio.Queue[tuple[np.ndarray, str]] = asyncio.Queue()
        self.finished_speaking = asyncio.Event()
        self._recorder = recorder

    async def run(self) -> None:
        silence = np.zeros(FRAME, dtype=np.int16)
        while True:
            item = None if self._queue.empty() else self._queue.get_nowait()
            samples = None if item is None else item[0]
            if item is not None and self._recorder is not None:
                self._recorder.mine.append((time.monotonic(), item[0], item[1]))
            chunks = (
                [silence]
                if samples is None
                else np.array_split(samples, max(1, len(samples) // FRAME))
            )
            for chunk in chunks:
                frame = rtc.AudioFrame(chunk.tobytes(), RATE, 1, len(chunk))
                await self.source.capture_frame(frame)
            if samples is not None:
                await self.source.wait_for_playout()
                self.finished_speaking.set()

    def say(self, samples: np.ndarray, text: str = "") -> None:
        self.finished_speaking.clear()
        self._queue.put_nowait((samples, text))


class AgentEar:
    """Notes when the agent last made a sound, from its audio track."""

    def __init__(self, recorder: Recorder | None = None) -> None:
        self._recorder = recorder
        self.last_sound = 0.0
        self.first_sound_after: float | None = None
        self._mark = 0.0

    def mark(self) -> None:
        self._mark, self.first_sound_after = time.monotonic(), None

    @property
    def marked(self) -> float:
        return self._mark

    async def listen(self, track: rtc.Track) -> None:
        async for event in rtc.AudioStream(track, sample_rate=RATE, num_channels=1):
            pcm = np.frombuffer(event.frame.data, dtype=np.int16)
            if self._recorder is not None:
                self._recorder.agent.append((time.monotonic(), pcm.astype(np.float32)))
            if pcm.size and float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2))) > SPEAKING_RMS:
                now = time.monotonic()
                self.last_sound = now
                if self.first_sound_after is None and self._mark:
                    self.first_sound_after = now - self._mark

    async def wait_until_quiet(self, timeout: float = 30) -> None:
        """Wait for the agent to start speaking after the mark, then to go quiet."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            spoke = self.last_sound > self._mark
            if spoke and time.monotonic() - self.last_sound > AGENT_QUIET_S:
                return
            await asyncio.sleep(0.05)


async def converse(
    room_name: str,
    who: str,
    lines: list[str],
    dispatch_metadata: str | None = None,
    recorder: Recorder | None = None,
) -> list[float]:
    """Join `room_name` as `who`, optionally dispatch the agent, and speak each line in turn.

    With `dispatch_metadata` None the agent is assumed to be dispatched already. Returns the
    gap, per turn, from the end of our audio to the agent's first sound.
    """
    settings = get_settings()
    key = settings.livekit_api_key.get_secret_value()
    secret = settings.livekit_api_secret.get_secret_value()
    audio = [synthesise(line, VOICES[who]) for line in lines]
    identity = f"{who}-sim"

    room = rtc.Room()
    ear = AgentEar(recorder)
    listeners: list[asyncio.Task[None]] = []

    @room.on("track_subscribed")
    def _on_track(track: rtc.Track, *_: object) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            listeners.append(asyncio.create_task(ear.listen(track)))

    async def on_transcript(reader: rtc.TextStreamReader, speaker: str) -> None:
        text = await reader.read_all()
        if (reader.info.attributes or {}).get("lk.transcription_final") == "true" and text.strip():
            label = f"{who.upper()} (heard)" if speaker == identity else "AGENT"
            print(f"{label:<19} {text.strip()}")
            if recorder is not None:
                recorder.said.append(
                    (time.monotonic(), "agent" if label == "AGENT" else who, text.strip())
                )

    room.register_text_stream_handler(
        "lk.transcription",
        lambda reader, speaker: listeners.append(
            asyncio.create_task(on_transcript(reader, speaker))
        ),
    )
    token = (
        api.AccessToken(key, secret)
        .with_identity(identity)
        .with_grants(api.VideoGrants(room_join=True, room=room_name))
        .to_jwt()
    )
    await room.connect(settings.livekit_url, token)
    line = Line(recorder)
    track = rtc.LocalAudioTrack.create_audio_track("mic", line.source)
    await room.local_participant.publish_track(
        track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    )
    pump = asyncio.create_task(line.run())

    if dispatch_metadata is not None:
        async with api.LiveKitAPI(settings.livekit_url, key, secret) as lk:
            await lk.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(
                    agent_name=settings.agent_name, room=room_name, metadata=dispatch_metadata
                )
            )
    ear.mark()
    await ear.wait_until_quiet(timeout=40)  # the agent's opening

    gaps: list[float] = []
    for samples, text in zip(audio, lines, strict=True):
        line.say(samples, text)
        await line.finished_speaking.wait()
        ear.mark()
        await ear.wait_until_quiet()
        if ear.first_sound_after is not None:
            gaps.append(ear.first_sound_after)

    await asyncio.sleep(3)  # let the agent hang up and start its after-call work
    pump.cancel()
    for task in listeners:
        task.cancel()
    await room.disconnect()
    return gaps
