"""The contractor reminder end to end, with stand-ins for the models."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from hisaab.agent.aftercall import after_reminder
from hisaab.agent.call import DailyLogCall, Stage
from hisaab.domain.models import (
    ContractorResponse,
    EventType,
    ReminderRequest,
    ResponseKind,
    WorkDraft,
    WorkEntry,
    Worker,
)
from hisaab.ledger.store import Store, open_store
from hisaab.reminder import case
from hisaab.reminder.hear import guarded
from hisaab.reminder.policy import next_opening, within_window
from hisaab.reminder.script import ReminderCall
from hisaab.reminder.script import Stage as RStage
from hisaab.settings import Settings
from hisaab.speech.days import spoken_day
from hisaab.speech.phone import parse_mobile, spoken_mobile
from hisaab.speech.replies import ReplyKind, is_filler, quick_reply
from hisaab.understand.decide import ReplyDecision
from hisaab.understand.extract import Heard, Intent

TODAY = date(2026, 11, 28)  # a Saturday
PHONE = "+919000000001"
NOON_IST = datetime(2026, 11, 28, 6, 30, tzinfo=UTC)  # 12:00 in India


class Words:
    """Extractor stand-in: every sentence is a reminder request naming Raju."""

    async def hear(
        self, text: str, today: date, draft: WorkDraft | None = None, asked: str | None = None
    ) -> Heard:
        return Heard(intent=Intent.REMIND, draft=WorkDraft(contractor_name="Raju"))


class Replies:
    def __init__(self, *kinds: ReplyKind) -> None:
        self._kinds = list(kinds)
        self.bars: list[float | None] = []

    async def reply_kind(
        self, readback: str, reply: str, bar: float | None = None
    ) -> ReplyDecision:
        self.bars.append(bar)
        return ReplyDecision(self._kinds.pop(0), 1.0, "keywords")


class Answers:
    def __init__(self, *responses: ContractorResponse) -> None:
        self._responses = list(responses)

    async def hear(self, text: str, today: date, owed: int) -> ContractorResponse:
        return self._responses.pop(0)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    async with open_store(tmp_path / "h.db") as s:
        worker = await s.register_worker(PHONE, "Mukul")
        for back in (3, 2, 1):
            entry = WorkEntry(
                work_date=TODAY - timedelta(days=back),
                contractor_name="Raju",
                agreed_rate=500,
                paid_amount=0,
            )
            await s.append(
                worker.id, EventType.ENTRY_CONFIRMED, {"entry": entry.model_dump(mode="json")}
            )
        yield s


def worker_call(store: Store, replies: Replies) -> DailyLogCall:
    return DailyLogCall(
        store=store,
        extractor=Words(),
        decider=replies,
        phone=PHONE,
        today=TODAY,
        clock=lambda: NOON_IST,
    )


async def ask_for_reminder(store: Store, replies: Replies) -> DailyLogCall:
    call = worker_call(store, replies)
    await call.opening()
    assert "मोबाइल नंबर" in (await call.hear("Raju ko yaad dilao")).text
    consent = await call.hear("98765 43210")
    assert call.stage is Stage.REMIND_CONSENT
    assert "नौ आठ सात छह पाँच" in consent.text  # the number, digit by digit
    assert "रिकॉर्ड होगी" in consent.text and "आपका नाम बताया" in consent.text
    return call


# --- the worker asks ---------------------------------------------------------


async def test_worker_consents_and_the_request_is_frozen(store: Store) -> None:
    replies = Replies(ReplyKind.CONFIRM)
    call = await ask_for_reminder(store, replies)
    done = await call.hear("haan karo")
    assert done.end_call and "थोड़ी देर में" in done.text
    assert replies.bars == [0.9]  # consent needs the higher bar
    assert call.worker is not None
    event = (await store.events(call.worker.id))[-1]
    assert event.type is EventType.REMINDER_REQUESTED
    request = ReminderRequest.model_validate(event.payload["request"])
    assert (request.owed, request.days, request.contractor_phone) == (1500, 3, "+919876543210")
    assert event.payload["consent"] == "haan karo"


async def test_worker_says_no_and_nothing_is_booked(store: Store) -> None:
    call = await ask_for_reminder(store, Replies(ReplyKind.CORRECT))
    assert (await call.hear("nahi rehne do")).end_call
    assert call.worker is not None
    assert not case.pending(await store.events(call.worker.id))


async def test_known_number_is_not_asked_again_and_calls_are_capped(store: Store) -> None:
    first = await ask_for_reminder(store, Replies(ReplyKind.CONFIRM))
    await first.hear("haan")

    second = worker_call(store, Replies(ReplyKind.CONFIRM))
    await second.opening()
    await second.hear("Raju ko phir yaad dilao")
    assert second.stage is Stage.REMIND_CONSENT  # the number is remembered
    await second.hear("haan")

    third = worker_call(store, Replies())
    await third.opening()
    reply = await third.hear("Raju ko yaad dilao")
    assert reply.end_call and "दो बार" in reply.text


async def test_nobody_owes(tmp_path: Path) -> None:
    async with open_store(tmp_path / "h.db") as s:
        await s.register_worker(PHONE, "Mukul")
        call = worker_call(s, Replies())
        await call.opening()
        assert (await call.hear("Raju ko yaad dilao")).end_call


# --- the contractor answers --------------------------------------------------


async def contractor_call(
    store: Store, answers: Answers, replies: Replies
) -> tuple[ReminderCall, Worker]:
    call = await ask_for_reminder(store, Replies(ReplyKind.CONFIRM))
    await call.hear("haan")
    assert call.worker is not None
    request, reminder_hash = call.requested[0]
    reminder = ReminderCall(
        store=store,
        reader=answers,
        decider=replies,
        worker=call.worker,
        request=request,
        reminder_hash=reminder_hash,
        today=TODAY,
    )
    return reminder, call.worker


async def test_opening_says_who_calls_and_that_it_is_recorded(store: Store) -> None:
    call, _ = await contractor_call(store, Answers(), Replies())
    opening = (await call.opening()).text
    assert opening.index("हिसाब की तरफ़") < opening.index("रिकॉर्ड हो रही है") < opening.index("बाकी")
    assert "एक हज़ार पाँच सौ रुपये" in opening


async def test_promise_is_read_back_and_confirmed(store: Store) -> None:
    saturday_week = TODAY + timedelta(days=7)
    call, worker = await contractor_call(
        store,
        Answers(ContractorResponse(kind=ResponseKind.PROMISE, promised_date=saturday_week)),
        Replies(ReplyKind.CONFIRM),
    )
    await call.opening()
    readback = await call.hear("agle shanivar ko de dunga")
    assert call.stage is RStage.CONFIRM
    assert "शनिवार" in readback.text and "एक हज़ार पाँच सौ रुपये" in readback.text
    assert (await call.hear("haan")).end_call
    response = ContractorResponse.model_validate(
        (await store.events(worker.id))[-1].payload["response"]
    )
    assert response.confirmed_by_contractor and response.amount == 1500


async def test_promise_without_a_day_asks_for_one(store: Store) -> None:
    call, _ = await contractor_call(
        store,
        Answers(
            ContractorResponse(kind=ResponseKind.PROMISE),
            ContractorResponse(kind=ResponseKind.PROMISE, promised_date=TODAY + timedelta(days=2)),
        ),
        Replies(),
    )
    await call.opening()
    assert "किस तारीख" in (await call.hear("haan de denge")).text
    assert call.stage is RStage.WHEN
    await call.hear("parson")
    assert call.stage is RStage.CONFIRM


@pytest.mark.parametrize("kind", [ResponseKind.DISPUTE, ResponseKind.SAYS_PAID])
async def test_disagreement_is_recorded_as_said(store: Store, kind: ResponseKind) -> None:
    call, worker = await contractor_call(
        store, Answers(ContractorResponse(kind=kind, reason="says 2 days only")), Replies()
    )
    await call.opening()
    assert (await call.hear("do hi din aaya tha")).end_call
    assert (await store.events(worker.id))[-1].payload["response"]["kind"] == kind


async def test_threat_ends_the_call_at_once(store: Store) -> None:
    call, worker = await contractor_call(
        store, Answers(ContractorResponse(kind=ResponseKind.THREAT)), Replies()
    )
    await call.opening()
    reply = await call.hear("dobara phone kiya to dekh lena")
    assert reply.end_call and reply.text == "धन्यवाद।"
    assert case.threatened(await store.events(worker.id))


async def test_worker_hears_the_answer_once(store: Store) -> None:
    call, _ = await contractor_call(
        store,
        Answers(ContractorResponse(kind=ResponseKind.PROMISE, promised_date=TODAY + timedelta(1))),
        Replies(ReplyKind.CONFIRM),
    )
    await call.opening()
    await call.hear("kal de dunga")
    await call.hear("haan")

    first = worker_call(store, Replies())
    opening = (await first.opening()).text
    assert opening.startswith("Raju जी ने कहा है कि वे कल तक एक हज़ार पाँच सौ रुपये देंगे")
    again = worker_call(store, Replies())
    assert "Raju जी ने कहा" not in (await again.opening()).text


# --- the pieces ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "phone"),
    [
        ("98765 43210", "+919876543210"),
        ("+91 98765-43210", "+919876543210"),
        ("०९८७६५४३२१०", "+919876543210"),
        ("नौ आठ सात छह पाँच, चार तीन दो एक शून्य", "+919876543210"),
        ("mera number hai nau aath saat chhe paanch char teen do ek zero", "+919876543210"),
        ("12345", None),
        ("1234567890", None),  # Indian mobiles start 6-9
    ],
)
def test_parse_mobile(said: str, phone: str | None) -> None:
    assert parse_mobile(said) == phone


def test_spoken_mobile_groups_of_five() -> None:
    assert spoken_mobile("+919876543210").count(",") == 1


def test_calling_hours_are_daytime_india() -> None:
    assert within_window(NOON_IST)
    late = datetime(2026, 11, 28, 14, 0, tzinfo=UTC)  # 19:30 IST
    assert not within_window(late)
    opens = next_opening(late)
    assert (opens.date(), opens.hour) == (date(2026, 11, 29), 10)


def test_guard_drops_an_amount_never_said() -> None:
    response = ContractorResponse(kind=ResponseKind.PROMISE, amount=2000)
    assert guarded(response, "haan de dunga", TODAY).amount is None


@pytest.mark.parametrize(
    ("said", "day"),
    [
        ("हाँ भाई, अगले शनिवार तक दे दूँगा", date(2026, 12, 5)),  # said on Saturday 28 Nov
        ("somvar ko de dunga", date(2026, 11, 30)),
        ("kal de dunga", date(2026, 11, 29)),
        ("parson tak", date(2026, 11, 30)),
        ("5 tarikh ko", date(2026, 12, 5)),
        ("30 तारीख तक", date(2026, 11, 30)),
        ("11 December तक", date(2026, 12, 11)),
        ("११ दिसंबर", date(2026, 12, 11)),  # Devanagari digits too
        ("15 जनवरी तक", date(2027, 1, 15)),
        ("11 November 2025 तक", date(2026, 11, 11)),  # recently past: the script says so
        ("baad mein dekhenge", None),
        ("kal ya parson", None),  # two days named: let the readback ask
    ],
)
def test_spoken_day(said: str, day: date | None) -> None:
    assert spoken_day(said, TODAY) == day


def test_code_resolves_the_day_over_the_model() -> None:
    model_said = ContractorResponse(kind=ResponseKind.PROMISE, promised_date=date(2027, 1, 3))
    assert guarded(model_said, "agle shanivar tak", TODAY).promised_date == date(2026, 12, 5)


def test_only_allowlisted_numbers_may_ring() -> None:
    def settings(**values: object) -> Settings:
        return Settings(_env_file=None, **values)  # type: ignore[call-arg]

    testing = settings(dial_allowlist="+919811111111, +919822222222")
    assert testing.may_dial("+919822222222")
    assert not testing.may_dial("+919876543210")
    assert not settings().may_dial("+919876543210")  # nothing rings by default
    assert settings(dial_any_number=True).may_dial("+919876543210")


# --- regressions from real calls -------------------------------------------------


async def test_pickup_greeting_is_not_an_answer_and_retry_repeats_only_the_question(
    store: Store,
) -> None:
    """A pickup "नमस्ते जी" is not an answer, and a retry asks only the question again: the
    notice is heard in full once, not re-read."""
    call, _ = await contractor_call(
        store,
        Answers(
            ContractorResponse(kind=ResponseKind.UNCLEAR),
            ContractorResponse(kind=ResponseKind.PROMISE, promised_date=TODAY + timedelta(1)),
        ),
        Replies(),
    )
    opening = await call.opening()
    assert not opening.interruptible
    again = await call.hear("नमस्ते जी")
    assert again.text == "आप ये पैसे कब तक देंगे?"  # no model call, not counted as confusion
    retry = await call.hear("मैंने कुछ बोला ही नहीं")
    assert "रिकॉर्ड" not in retry.text and retry.text.endswith("आप ये पैसे कब तक देंगे?")
    assert not retry.end_call
    readback = await call.hear("kal de dunga")
    assert call.stage is RStage.CONFIRM, readback.text


async def test_worker_saying_haan_ji_after_the_greeting_is_asked_again(store: Store) -> None:
    call = worker_call(store, Replies())
    greeting = await call.opening()
    reply = await call.hear("हाँ जी")
    assert reply.text == greeting.text and call.retries == 0


def test_only_test_numbers_may_ring_out_of_hours() -> None:
    def settings(**values: object) -> Settings:
        return Settings(_env_file=None, **values)  # type: ignore[call-arg]

    testing = settings(dial_allowlist="+919811111111", dial_test_any_hour=True)
    assert testing.ignores_calling_hours("+919811111111")
    assert not testing.ignores_calling_hours("+919876543210")
    assert not settings(dial_allowlist="+919811111111").ignores_calling_hours("+919811111111")
    production = settings(dial_any_number=True, dial_test_any_hour=True)
    assert not production.ignores_calling_hours("+919811111111")


@pytest.mark.parametrize(
    ("said", "kind"),
    [("हाँ।", ReplyKind.CONFIRM), ("हाँ, सही है।", ReplyKind.CONFIRM), ("नहीं।", ReplyKind.CORRECT)],
)
def test_danda_does_not_hide_a_yes(said: str, kind: ReplyKind) -> None:
    """Sarvam ends sentences with "।"; on the real call "हाँ।" missed the keyword path."""
    assert quick_reply(said) is kind


def test_danda_does_not_hide_a_greeting() -> None:
    assert is_filler("हाँ।") and is_filler("हेलो।") and not is_filler("हाँ, कल दे दूँगा।")


@pytest.mark.parametrize(
    ("promised", "line"),
    [(TODAY - timedelta(days=17), "निकल चुकी"), (TODAY + timedelta(days=200), "बहुत आगे")],
)
async def test_unusable_date_is_explained(store: Store, promised: date, line: str) -> None:
    call, _ = await contractor_call(
        store,
        Answers(ContractorResponse(kind=ResponseKind.PROMISE, promised_date=promised)),
        Replies(),
    )
    await call.opening()
    reply = await call.hear("11 November tak de dunga")
    assert line in reply.text and call.stage is RStage.WHEN


async def test_a_bare_date_is_resolved_without_the_model(store: Store) -> None:
    call, _ = await contractor_call(
        store, Answers(ContractorResponse(kind=ResponseKind.PROMISE)), Replies()
    )
    await call.opening()
    await call.hear("haan de denge")  # promise, no date -> asked for one
    assert call.stage is RStage.WHEN and call.expects_short_reply
    readback = await call.hear("11 December तक।")  # Answers has nothing left: no model call
    assert "ग्यारह दिसंबर" in readback.text and call.stage is RStage.CONFIRM


async def test_picked_up_but_silent_is_not_told_as_no_pickup(store: Store) -> None:
    """A contractor who picks up but says nothing is reported as no reply, not as no pickup."""
    call, _ = await contractor_call(store, Answers(), Replies())
    await call.opening()
    await after_reminder(call, NoVerifier(), call_id="test")  # type: ignore[arg-type]
    opening = (await worker_call(store, Replies()).opening()).text
    assert "कॉल उठाई, पर कोई जवाब नहीं दिया" in opening


class NoVerifier:
    """after_reminder only calls the verifier when there is an answer to check."""


async def test_what_are_you_saying_is_explained_and_small_talk_steered_back(
    store: Store,
) -> None:
    """Small talk ("आपने खाना खा लिया?") and "आप क्या कह रहे हो?" are not failures: the agent
    explains who it is, steers back to the question, and keeps listening."""
    call, _ = await contractor_call(
        store,
        Answers(
            ContractorResponse(kind=ResponseKind.OFF_TOPIC),
            ContractorResponse(kind=ResponseKind.CLARIFY),
            ContractorResponse(kind=ResponseKind.PROMISE, promised_date=TODAY + timedelta(1)),
        ),
        Replies(),
    )
    await call.opening()
    steer = await call.hear("आपने खाना खा लिया?")
    assert "सिर्फ़ Mukul जी के पैसों" in steer.text and "सुनाई नहीं" not in steer.text
    explain = await call.hear("आप क्या कह रहे हो?")
    assert "हिसाब से बोल रही" in explain.text and "एक हज़ार पाँच सौ रुपये" in explain.text
    assert not explain.end_call and call.retries == 0
    await call.hear("kal de dunga")
    assert call.stage is RStage.CONFIRM


async def test_endless_detours_end_politely(store: Store) -> None:
    off = ContractorResponse(kind=ResponseKind.OFF_TOPIC)
    call, _ = await contractor_call(store, Answers(off, off, off, off), Replies())
    await call.opening()
    for _ in range(3):
        assert not (await call.hear("gaana suna?")).end_call
    assert (await call.hear("gaana suna?")).end_call
