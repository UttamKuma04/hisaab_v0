"""Haq: counting work days for the welfare board, and the call that tells the worker."""

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest

from hisaab.agent.call import DailyLogCall, Stage
from hisaab.domain.models import EventType, WorkDraft, WorkEntry
from hisaab.haq.progress import standing
from hisaab.ledger.store import Store, open_store
from hisaab.speech.haq_lines import asks_about_welfare, spoken_age
from hisaab.speech.replies import ReplyKind, leading_answer
from hisaab.understand.extract import Heard, Intent
from tests.test_call import PHONE, TODAY, ScriptedDecider, ScriptedExtractor, log


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    async with open_store(tmp_path / "h.db") as s:
        await s.register_worker(PHONE, "Mukul")
        yield s


async def work_days(store: Store, days: int, start_back: int = 1) -> str:
    """`days` separate fully paid days of work, ending `start_back` days before TODAY."""
    worker = await store.worker_by_phone(PHONE)
    assert worker is not None
    for back in range(start_back, start_back + days):
        entry = WorkEntry(
            work_date=TODAY - timedelta(days=back),
            contractor_name="Salim",
            agreed_rate=500,
            paid_amount=500,
        )
        await store.append(
            worker.id, EventType.ENTRY_CONFIRMED, {"entry": entry.model_dump(mode="json")}
        )
    return worker.id


def make_call(store: Store, extractor: ScriptedExtractor, decider: ScriptedDecider) -> DailyLogCall:
    return DailyLogCall(store=store, extractor=extractor, decider=decider, phone=PHONE, today=TODAY)


def welfare() -> Heard:
    return Heard(intent=Intent.WELFARE, draft=WorkDraft())


# --- counting ---------------------------------------------------------------


async def test_days_are_distinct_dates_within_twelve_months(store: Store) -> None:
    worker_id = await work_days(store, 10)
    await work_days(store, 3, start_back=1)  # the same three days logged again
    await work_days(store, 5, start_back=400)  # too old to count
    s = standing(await store.events(worker_id), TODAY)
    assert s.days == 10
    assert s.remaining == 80
    assert s.status == "building_days"


async def test_ninety_days_make_a_worker_ready(store: Store) -> None:
    worker_id = await work_days(store, 90)
    s = standing(await store.events(worker_id), TODAY)
    assert s.has_days and s.status == "ready_to_register"
    assert "work" not in s.missing_documents  # the record is the 90-day certificate


async def test_profile_decides_age_and_benefits(store: Store) -> None:
    worker_id = await work_days(store, 90)
    await store.append(worker_id, EventType.PROFILE_UPDATED, {"age": 64})
    assert standing(await store.events(worker_id), TODAY).status == "not_eligible_age"
    await store.append(
        worker_id, EventType.PROFILE_UPDATED, {"age": 34, "children_in_school": True}
    )
    s = standing(await store.events(worker_id), TODAY)
    assert s.status == "ready_to_register"
    assert s.benefits()[0].id == "education"  # theirs first


# --- spoken input -----------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "age"),
    [
        ("चालीस साल", 40),
        ("40 saal", 40),
        ("chalis", 40),
        ("मेरी उम्र बत्तीस है", 32),
        ("pata nahi", None),
    ],
)
def test_spoken_age(said: str, age: int | None) -> None:
    assert spoken_age(said) == age


@pytest.mark.parametrize(
    ("said", "kind"),
    [
        ("हाँ, दो बच्चे स्कूल जाते हैं।", ReplyKind.CONFIRM),
        ("जी नहीं, अभी छोटे हैं", ReplyKind.CORRECT),
        ("नहीं", ReplyKind.CORRECT),
        ("दो बच्चे हैं, एक स्कूल जाता है", None),  # no leading answer: Jev decides
    ],
)
def test_leading_answer(said: str, kind: ReplyKind | None) -> None:
    assert leading_answer(said) is kind


def test_welfare_words() -> None:
    assert asks_about_welfare("मेरा लेबर कार्ड कैसे बनेगा")
    assert asks_about_welfare("sarkar se kya milega")
    assert not asks_about_welfare("Raju ke liye kaam kiya")


# --- the call ---------------------------------------------------------------


async def test_the_ninetieth_day_offers_the_board(store: Store) -> None:
    worker_id = await work_days(store, 89)
    call = make_call(
        store,
        ScriptedExtractor(log(contractor_name="Uttam", agreed_rate=500, paid_amount=0)),
        ScriptedDecider(ReplyKind.CONFIRM, ReplyKind.CONFIRM, ReplyKind.CONFIRM),
    )
    await call.opening()
    await call.hear("Uttam ke liye kaam kiya, 500 bola tha, kuch nahi mila")
    saved = await call.hear("haan")
    assert not saved.end_call
    assert call.stage is Stage.HAQ_OFFER
    assert "बधाई" in saved.text and "नब्बे" in saved.text

    assert "उम्र" in (await call.hear("haan batao")).text
    assert call.stage is Stage.HAQ_AGE
    await call.hear("पैंतीस साल")
    assert call.stage is Stage.HAQ_CHILDREN
    done = await call.hear("haan do bachche school jaate hain")
    assert done.end_call
    assert "पच्चीस रुपये" in done.text  # the fee
    assert "पढ़ाई" in done.text  # education, because the children are in school

    s = standing(await store.events(worker_id), TODAY)
    assert s.profile.age == 35 and s.profile.children_in_school is True


async def test_an_ordinary_day_says_how_many_days_are_left(store: Store) -> None:
    await work_days(store, 40)
    call = make_call(
        store,
        ScriptedExtractor(log(contractor_name="Uttam", agreed_rate=500, paid_amount=500)),
        ScriptedDecider(ReplyKind.CONFIRM),
    )
    await call.opening()
    await call.hear("Uttam ke liye kaam kiya, 500 mile")
    done = await call.hear("haan")
    assert done.end_call
    assert "नब्बे में से इकतालीस दिन" in done.text
    assert done.text.endswith("धन्यवाद।")


async def test_asking_about_the_card_mid_way_tells_days_left(store: Store) -> None:
    worker_id = await work_days(store, 60)
    await store.append(
        worker_id, EventType.PROFILE_UPDATED, {"age": 30, "children_in_school": False}
    )
    call = make_call(store, ScriptedExtractor(welfare()), ScriptedDecider())
    await call.opening()
    done = await call.hear("labour card kaise banega")
    assert done.end_call
    assert "साठ दिन" in done.text and "तीस दिन और" in done.text


async def test_an_age_we_cannot_hear_is_asked_again(store: Store) -> None:
    await work_days(store, 90)
    call = make_call(store, ScriptedExtractor(welfare()), ScriptedDecider())
    await call.opening()
    await call.hear("sarkar se kya milega")
    assert call.stage is Stage.HAQ_AGE
    again = await call.hear("pata nahi")
    assert call.stage is Stage.HAQ_AGE and "उम्र" in again.text
