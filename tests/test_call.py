"""The whole daily-log conversation, with stand-ins for the models."""

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest

from hisaab.agent.call import DailyLogCall, Stage
from hisaab.domain.models import EventType, WorkDraft
from hisaab.ledger.store import Store, open_store
from hisaab.speech.replies import ReplyKind
from hisaab.understand.decide import ReplyDecision
from hisaab.understand.extract import Heard, Intent

TODAY = date(2026, 11, 28)
PHONE = "+919000000001"


class ScriptedExtractor:
    """Returns the next scripted result for each sentence it hears."""

    def __init__(self, *results: Heard) -> None:
        self._results = list(results)

    async def hear(
        self, text: str, today: date, draft: WorkDraft | None = None, asked: str | None = None
    ) -> Heard:
        return self._results.pop(0)


class ScriptedDecider:
    def __init__(self, *kinds: ReplyKind) -> None:
        self._kinds = list(kinds)

    async def reply_kind(
        self, readback: str, reply: str, bar: float | None = None
    ) -> ReplyDecision:
        return ReplyDecision(self._kinds.pop(0), 1.0, "keywords")


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    async with open_store(tmp_path / "h.db") as s:
        await s.register_worker(PHONE, "Mukul")
        yield s


def make_call(store: Store, extractor: ScriptedExtractor, decider: ScriptedDecider) -> DailyLogCall:
    return DailyLogCall(
        store=store,
        extractor=extractor,
        decider=decider,
        phone=PHONE,
        today=TODAY,
    )


def log(**fields: object) -> Heard:
    return Heard(intent=Intent.LOG_WORK, draft=WorkDraft.model_validate(fields))


async def test_one_sentence_log_is_read_back_and_saved(store: Store) -> None:
    call = make_call(
        store,
        ScriptedExtractor(log(contractor_name="Raju", agreed_rate=500, paid_amount=0)),
        ScriptedDecider(ReplyKind.CONFIRM),
    )
    opening = await call.opening()
    assert "Mukul" in opening.text

    reply = await call.hear("Raju ke liye kaam kiya, 500 bola tha, kuch nahi mila")
    assert call.stage is Stage.CONFIRM
    assert "पाँच सौ रुपये" in reply.text

    done = await call.hear("haan")
    assert done.end_call
    assert "पाँच सौ रुपये बाकी" in done.text
    assert call.worker is not None
    events = await store.events(call.worker.id)
    assert events[-1].type is EventType.ENTRY_CONFIRMED
    assert events[-1].payload["entry"]["agreed_rate"] == 500


async def test_missing_fields_are_asked_for(store: Store) -> None:
    call = make_call(
        store,
        ScriptedExtractor(log(contractor_name="Raju"), log(agreed_rate=600), log(paid_amount=200)),
        ScriptedDecider(),
    )
    await call.opening()
    assert "कितने रुपये बोले" in (await call.hear("Raju ke saath kaam kiya")).text
    assert "कितने रुपये मिले" in (await call.hear("chhe sau")).text  # "chhe sau" heard as 600
    assert call.stage is Stage.CAPTURE
    reply = await call.hear("do sau mile")
    assert call.stage is Stage.CONFIRM
    assert "छह सौ रुपये बोले थे" in reply.text


async def test_an_amount_the_worker_never_said_is_asked_again(store: Store) -> None:
    call = make_call(
        store,
        ScriptedExtractor(log(contractor_name="Raju", agreed_rate=800, paid_amount=0)),
        ScriptedDecider(),
    )
    await call.opening()
    reply = await call.hear("Raju ke liye kaam kiya, paanch sau bola, kuch nahi mila")
    assert call.draft.agreed_rate is None
    assert "कितने रुपये बोले" in reply.text


async def test_correction_in_the_reply_is_applied(store: Store) -> None:
    call = make_call(
        store,
        ScriptedExtractor(
            log(contractor_name="Raju", agreed_rate=500, paid_amount=0),
            log(agreed_rate=600),
        ),
        ScriptedDecider(ReplyKind.CORRECT),
    )
    await call.opening()
    await call.hear("Raju, 500 bola, kuch nahi mila")
    reply = await call.hear("nahi nahi, 600 bola tha")
    assert call.stage is Stage.CONFIRM
    assert "छह सौ रुपये बोले थे" in reply.text


async def test_balance_question_answers_from_the_ledger(store: Store) -> None:
    call = make_call(
        store,
        ScriptedExtractor(Heard(intent=Intent.ASK_BALANCE, draft=WorkDraft())),
        ScriptedDecider(),
    )
    await call.opening()
    reply = await call.hear("kitna baaki hai")
    assert "कुछ बाकी नहीं" in reply.text
    assert not reply.end_call


async def test_new_caller_is_registered_by_name(tmp_path: Path) -> None:
    async with open_store(tmp_path / "h.db") as store:
        call = make_call(store, ScriptedExtractor(), ScriptedDecider())
        call.phone = "+919999999999"
        assert "नाम" in (await call.opening()).text
        await call.hear("mera naam Sunil hai")
        assert call.worker is not None
        assert call.worker.name == "Sunil"
        assert call.stage is Stage.CAPTURE


async def test_call_ends_politely_after_repeated_confusion(store: Store) -> None:
    other = Heard(intent=Intent.OTHER, draft=WorkDraft())
    call = make_call(store, ScriptedExtractor(other, other, other, other), ScriptedDecider())
    await call.opening()
    first = await call.hear("kya bol rahe ho")
    assert not first.end_call and "नमस्ते" not in first.text  # re-asks, without the greeting
    assert not (await call.hear("pata nahi bhai")).end_call
    assert not (await call.hear("network kharab hai")).end_call
    assert not (await call.hear("")).end_call  # silence is not a failed try
    last = await call.hear("signal nahi aa raha")
    assert last.end_call and "नहीं लिखा" in last.text  # honest: nothing was saved


async def test_a_bare_name_answers_the_name_question(store: Store) -> None:
    """The model returns nothing for an unfamiliar name; the answer is read directly."""
    nothing = Heard(intent=Intent.OTHER, draft=WorkDraft())
    call = make_call(
        store,
        ScriptedExtractor(log(agreed_rate=500, paid_amount=300), nothing),
        ScriptedDecider(),
    )
    await call.opening()
    asked = await call.hear("मैंने ₹500 बोला था, मुझे ₹300 मिला।")
    assert "ठेकेदार" in asked.text
    readback = await call.hear("भाविस, भाविस सोनी।")
    assert call.stage is Stage.CONFIRM
    assert "भाविस सोनी ठेकेदार" in readback.text
