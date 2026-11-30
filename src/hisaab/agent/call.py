"""The daily-log call as a small state machine, with no LiveKit in it.

Each worker turn goes in as text and comes out as what to say next plus whether the call is
over. Keeping this free of audio and network code means the whole conversation is unit-tested
(tests/test_call.py) and the LiveKit agent is only plumbing.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Protocol

from hisaab.domain.models import (
    Event,
    EventType,
    ReminderRequest,
    WorkDraft,
    WorkEntry,
    Worker,
)
from hisaab.haq import progress as haq
from hisaab.ledger import balances
from hisaab.ledger.balances import ContractorBalance
from hisaab.ledger.ledger import Ledger
from hisaab.reminder import case
from hisaab.speech import haq_lines as rights
from hisaab.speech import readback as say
from hisaab.speech import reminder_lines as remind
from hisaab.speech.amounts import amounts_heard, unheard
from hisaab.speech.names import spoken_name
from hisaab.speech.phone import parse_mobile
from hisaab.speech.replies import ReplyKind, is_filler, leading_answer
from hisaab.speech.trades import trade_in
from hisaab.understand.decide import ReplyDecision
from hisaab.understand.extract import Heard, Intent

logger = logging.getLogger(__name__)

# How many times we ask again before ending the call politely; a long call is a failed call.
MAX_RETRIES = 3
# "Haan ji" or "hello" where we wait for content: re-ask, up to this often, without counting it.
MAX_FILLERS = 2
# Calling a contractor in the worker's name needs a clearer yes than confirming an entry.
CONSENT_BAR = 0.9


class HearsWork(Protocol):
    async def hear(
        self, text: str, today: date, draft: WorkDraft | None = None, asked: str | None = None
    ) -> Heard: ...


class DecidesReplies(Protocol):
    async def reply_kind(
        self, readback: str, reply: str, bar: float | None = None
    ) -> ReplyDecision: ...


class Stage(StrEnum):
    NAME = "name"
    CAPTURE = "capture"
    CONFIRM = "confirm"
    REMIND_WHO = "remind_who"
    REMIND_NUMBER = "remind_number"
    REMIND_CONSENT = "remind_consent"
    HAQ_OFFER = "haq_offer"  # just crossed 90 days: want to hear what the board gives?
    HAQ_AGE = "haq_age"
    HAQ_CHILDREN = "haq_children"
    DONE = "done"


@dataclass(frozen=True)
class Reply:
    text: str
    end_call: bool = False
    interruptible: bool = True


@dataclass
class DailyLogCall:
    store: Ledger
    extractor: HearsWork
    decider: DecidesReplies
    phone: str
    today: date
    worker: Worker | None = None
    stage: Stage = Stage.CAPTURE
    draft: WorkDraft = field(default_factory=WorkDraft)
    last_question: str = ""
    retries: int = 0
    fillers: int = 0
    transcript: list[tuple[str, str]] = field(default_factory=list)
    confirmed: list[tuple[WorkEntry, str]] = field(default_factory=list)  # entry, event hash
    requested: list[tuple[ReminderRequest, str]] = field(default_factory=list)
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    _remind_about: ContractorBalance | None = field(default=None, init=False)
    _request: ReminderRequest | None = field(default=None, init=False)
    board_days: int | None = field(default=None, init=False)
    _asking: str | None = field(
        default=None, init=False
    )  # the draft field just asked for  # last count told, for the live view

    @property
    def expects_short_reply(self) -> bool:
        return self.stage in (
            Stage.CONFIRM,
            Stage.REMIND_CONSENT,
            Stage.HAQ_OFFER,
            Stage.HAQ_AGE,
            Stage.HAQ_CHILDREN,
        )

    def snapshot(self) -> dict[str, object]:
        """What the call has heard so far, for a live view (no phone numbers)."""
        return {
            "flow": "daily_log",
            "stage": self.stage.value,
            "worker": self.worker.name if self.worker else None,
            "draft": self.draft.model_dump(mode="json", exclude={"contractor_phone"}),
            "saved": len(self.confirmed),
            "reminders_booked": len(self.requested),
            "board_days": self.board_days,
        }

    async def opening(self) -> Reply:
        self.worker = await self.store.worker_by_phone(self.phone)
        if self.worker is None:
            self.stage = Stage.NAME
            return self._ask(say.ask_name())
        self.stage = Stage.CAPTURE
        told = await self._tell_news()
        return self._ask(" ".join([*told, say.greeting(self.worker.name)]))

    async def hear(self, text: str) -> Reply:
        text = text.strip()
        if not text:  # noise the speech-to-text heard as nothing: not a turn, say nothing
            return Reply("")
        self.transcript.append(("worker", text))
        match self.stage:
            case Stage.NAME:
                return await self._on_name(text)
            case Stage.CAPTURE:
                return await self._on_capture(text)
            case Stage.CONFIRM:
                return await self._on_confirm(text)
            case Stage.REMIND_WHO:
                return await self._on_remind_who(text)
            case Stage.REMIND_NUMBER:
                return self._on_remind_number(text)
            case Stage.REMIND_CONSENT:
                return await self._on_remind_consent(text)
            case Stage.HAQ_OFFER:
                return await self._on_haq_offer(text)
            case Stage.HAQ_AGE:
                return await self._on_haq_age(text)
            case Stage.HAQ_CHILDREN:
                return await self._on_haq_children(text)
            case Stage.DONE:
                return Reply("", end_call=True)

    def transcript_text(self) -> str:
        return "\n".join(f"{who.capitalize()}: {line}" for who, line in self.transcript)

    # --- stages ----------------------------------------------------------

    async def _on_name(self, text: str) -> Reply:
        name = spoken_name(text)
        if not name:
            return self._retry()
        self.worker = await self.store.register_worker(self.phone, name)
        self.stage = Stage.CAPTURE
        self.retries = 0
        return self._ask(f"{say.welcome_named(name)} {say.greeting(None)}")

    async def _on_capture(self, text: str) -> Reply:
        assert self.worker is not None
        correcting = bool(self.draft.model_dump(exclude_none=True))
        if is_filler(text) and self.fillers < MAX_FILLERS:
            self.fillers += 1
            return self._ask(self.last_question)
        heard = await self.extractor.hear(
            text,
            self.today,
            self.draft if correcting else None,
            asked=self.last_question if self._asking else None,
        )

        if heard.intent is Intent.ASK_BALANCE and not correcting:
            events = await self.store.events(self.worker.id)
            return self._ask(say.balance_answer(balances.balances(events)))
        if heard.intent is Intent.REMIND and not correcting:
            return await self._start_reminder(f"{heard.draft.contractor_name or ''} {text}")
        welfare = heard.intent is Intent.WELFARE or (
            heard.intent is Intent.OTHER and rights.asks_about_welfare(text)
        )
        if welfare and not correcting:
            return await self._haq_next()

        update = self._answer_to_asked(self._guarded(heard.draft, text), text)
        if heard.intent is Intent.OTHER and not update.model_dump(exclude_none=True):
            return self._retry()

        self.draft = self.draft.merged(update)
        self.retries = 0
        if missing := self.draft.missing():
            self._asking = missing[0]
            return self._ask(say.question_for(missing[0]))
        self._asking = None
        self.stage = Stage.CONFIRM
        return self._ask(say.readback(self.draft, self.today))

    async def _on_confirm(self, text: str) -> Reply:
        decision = await self.decider.reply_kind(self.last_question, text)
        logger.info(
            "reply_decision",
            extra={
                "kind": decision.kind,
                "source": decision.source,
                "confidence": decision.confidence,
            },
        )
        if decision.kind is ReplyKind.CONFIRM:
            return await self._save()
        if decision.kind is ReplyKind.CORRECT:
            self.stage = Stage.CAPTURE
            if len(text.split()) <= 2:  # a bare "nahi": ask what is wrong
                return self._ask(say.correction_prompt())
            return await self._on_capture(text)  # the reply itself carries the correction
        return self._retry()

    async def _save(self) -> Reply:
        assert self.worker is not None
        entry = WorkEntry.from_draft(self.draft, self.today)
        event = await self.store.append(
            self.worker.id,
            EventType.ENTRY_CONFIRMED,
            {"entry": entry.model_dump(mode="json"), "said": self.transcript_text()},
        )
        self.confirmed.append((entry, event.hash))
        events = await self.store.events(self.worker.id)
        balance = balances.balance_for(events, entry.contractor_name)
        before, after = haq.standing(events[:-1], self.today), haq.standing(events, self.today)
        self.board_days = after.days
        if after.status == "ready_to_register" and not before.has_days:
            self.stage = Stage.HAQ_OFFER
            self.retries = 0
            return self._ask(say.saved(entry, balance, then=rights.offer(after.board)))
        then = " ".join(part for part in (rights.progress(after), "धन्यवाद।") if part)
        return self._close(say.saved(entry, balance, then=then))

    # --- the reminder: which contractor, their number, the worker's yes ---

    async def _start_reminder(self, said: str) -> Reply:
        events = await self._events()
        owing = case.owing(events)
        if not owing:
            return self._close(remind.nobody_owes())
        balance = case.find_contractor(events, said) or (owing[0] if len(owing) == 1 else None)
        if balance is None:
            self.stage = Stage.REMIND_WHO
            return self._ask(remind.which_contractor())
        return self._remind(balance, events)

    async def _on_remind_who(self, text: str) -> Reply:
        assert self.worker is not None
        heard = await self.extractor.hear(text, self.today)
        events = await self._events()
        balance = case.find_contractor(events, f"{heard.draft.contractor_name or ''} {text}")
        if balance is None:
            return self._retry()
        return self._remind(balance, events)

    def _remind(self, balance: ContractorBalance, events: list[Event]) -> Reply:
        if case.calls_left(events, balance.contractor_name) == 0:
            return self._close(remind.no_calls_left(balance.contractor_name))
        self._remind_about = balance
        self.retries = 0
        phone = case.known_phone(events, balance.contractor_name)
        if phone is None:
            self.stage = Stage.REMIND_NUMBER
            return self._ask(remind.ask_number(balance.contractor_name))
        return self._ask_consent(phone)

    def _on_remind_number(self, text: str) -> Reply:
        phone = parse_mobile(text)
        if phone is None:
            return self._retry()
        return self._ask_consent(phone)

    def _ask_consent(self, phone: str) -> Reply:
        assert self._remind_about is not None
        self._request = case.request_for(self._remind_about, phone)
        self.stage = Stage.REMIND_CONSENT
        self.retries = 0
        return self._ask(remind.consent(self._request))

    async def _on_remind_consent(self, text: str) -> Reply:
        assert self.worker is not None and self._request is not None
        decision = await self.decider.reply_kind(self.last_question, text, bar=CONSENT_BAR)
        if decision.kind is ReplyKind.CORRECT:
            return self._close(remind.declined())
        if decision.kind is not ReplyKind.CONFIRM:
            return self._retry()
        event = await self.store.append(
            self.worker.id,
            EventType.REMINDER_REQUESTED,
            {
                "request": self._request.model_dump(mode="json"),
                "asked": self.last_question,  # exactly what the worker agreed to
                "consent": text,  # the worker's own words
                "said": self.transcript_text(),
            },
        )
        self.requested.append((self._request, event.hash))
        return self._close(remind.booked(self._request.contractor_name, self.clock()))

    # --- Haq: where the worker stands with the welfare board ----------------

    async def _haq_next(self) -> Reply:
        """Ask what we still need to know about the worker, then tell them where they stand."""
        events = await self._events()
        standing = haq.standing(events, self.today)
        self.board_days = standing.days
        self.retries = 0
        if standing.profile.age is None:
            self.stage = Stage.HAQ_AGE
            return self._ask(rights.ask_age())
        if standing.profile.children_in_school is None and standing.age_ok:
            self.stage = Stage.HAQ_CHILDREN
            return self._ask(rights.ask_children())
        return self._close(rights.answer(standing))

    async def _yes_no(self, text: str) -> ReplyKind:
        """The answer to a factual yes/no question: leading words first, then Jev."""
        return (
            leading_answer(text) or (await self.decider.reply_kind(self.last_question, text)).kind
        )

    async def _on_haq_offer(self, text: str) -> Reply:
        kind = await self._yes_no(text)
        if kind is ReplyKind.CONFIRM:
            return await self._haq_next()
        if kind is ReplyKind.CORRECT:
            return self._close(rights.maybe_later())
        return self._retry()

    async def _on_haq_age(self, text: str) -> Reply:
        age = rights.spoken_age(text)
        if age is None:
            return self._retry()
        await self._update_profile({"age": age}, text)
        return await self._haq_next()

    async def _on_haq_children(self, text: str) -> Reply:
        kind = await self._yes_no(text)
        if kind not in (ReplyKind.CONFIRM, ReplyKind.CORRECT):
            return self._retry()
        await self._update_profile({"children_in_school": kind is ReplyKind.CONFIRM}, text)
        return await self._haq_next()

    async def _update_profile(self, facts: dict[str, object], said: str) -> None:
        assert self.worker is not None
        await self.store.append(
            self.worker.id,
            EventType.PROFILE_UPDATED,
            {**facts, "asked": self.last_question, "said": said},
        )

    async def _tell_news(self) -> list[str]:
        """What contractors answered since the worker last called; each item told once."""
        assert self.worker is not None
        lines = []
        for item in case.news(await self._events()):
            lines.append(remind.news_line(item, self.today))
            await self.store.append(
                self.worker.id, EventType.WORKER_INFORMED, {"about": item.event_hash}
            )
        return lines

    # --- helpers ---------------------------------------------------------

    async def _events(self) -> list[Event]:
        assert self.worker is not None
        return await self.store.events(self.worker.id)

    def _close(self, text: str) -> Reply:
        self.stage = Stage.DONE
        return self._ask(text, end_call=True)

    def _answer_to_asked(self, update: WorkDraft, text: str) -> WorkDraft:
        """When we asked for one field and the model didn't fill it, read the short answer
        ourselves: a name for a name question, the one amount said for an amount question."""
        asked = self._asking
        if asked is None or getattr(update, asked) is not None:
            return update
        if asked == "contractor_name":
            value: object = spoken_name(text)
        else:
            heard = amounts_heard(text)
            value = heard.pop() if len(heard) == 1 else None
        if value is None:
            return update
        logger.info("answer_read_directly", extra={"field": asked})
        return update.model_copy(update={asked: value})

    def _guarded(self, update: WorkDraft, text: str) -> WorkDraft:
        """Fill the trade from the word list if the model missed it, and drop any amount the
        worker can't be heard saying, so we ask for it instead."""
        if update.work is None and (trade := trade_in(text)):
            update = update.model_copy(update={"work": trade})
        doubtful = unheard([update.agreed_rate, update.paid_amount], text)
        if not doubtful:
            return update
        logger.warning("amount_not_heard", extra={"amounts": doubtful, "text": text})
        cleared = {
            f: None for f in ("agreed_rate", "paid_amount") if getattr(update, f) in doubtful
        }
        return update.model_copy(update=cleared)

    def _retry(self) -> Reply:
        self.retries += 1
        if self.retries > MAX_RETRIES:
            self.stage = Stage.DONE
            return self._ask(say.give_up(), end_call=True)
        capturing = self.stage is Stage.CAPTURE
        field = self._asking if capturing else None
        # never repeat the greeting: re-ask only what we want to hear
        question = say.what_to_say() if capturing and field is None else self.last_question
        text = say.try_again(question, self.retries, field)
        self.transcript.append(("agent", text))  # last_question stays the real question
        return Reply(text)

    def _ask(self, text: str, end_call: bool = False) -> Reply:
        self.last_question = text
        self.transcript.append(("agent", text))
        return Reply(text, end_call=end_call)
