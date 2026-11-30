from datetime import date
from pathlib import Path

import aiosqlite
import pytest

from hisaab.agent.aftercall import unchecked
from hisaab.documents.paper import inr
from hisaab.domain.models import EventType, WorkEntry
from hisaab.ledger.balances import balance_for, balances
from hisaab.ledger.chain import first_broken
from hisaab.ledger.store import open_store


def entry(rate: int, paid: int, name: str = "Raju") -> dict[str, object]:
    e = WorkEntry(
        work_date=date(2026, 11, 20), contractor_name=name, agreed_rate=rate, paid_amount=paid
    )
    return {"entry": e.model_dump(mode="json")}


async def test_chain_holds_and_balances_add_up(tmp_path: Path) -> None:
    async with open_store(tmp_path / "h.db") as store:
        worker = await store.register_worker("+911", "Mukul")
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, entry(500, 0))
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, entry(500, 200, "raju thekedar"))
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, entry(600, 600, "Suresh"))
        events = await store.events(worker.id)

    assert first_broken(events) is None
    raju = balance_for(events, "Raju ji")
    assert raju is not None
    assert (raju.days, raju.agreed, raju.paid, raju.owed) == (2, 1000, 200, 800)
    assert [b.owed for b in balances(events)] == [800, 0]


async def test_events_cannot_be_edited_or_deleted(tmp_path: Path) -> None:
    path = tmp_path / "h.db"
    async with open_store(path) as store:
        worker = await store.register_worker("+911", "Mukul")
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, entry(500, 0))
    async with aiosqlite.connect(path) as db:
        with pytest.raises(aiosqlite.IntegrityError, match="append-only"):
            await db.execute("UPDATE events SET payload = '{}'")
        with pytest.raises(aiosqlite.IntegrityError, match="append-only"):
            await db.execute("DELETE FROM events")


async def test_tampering_is_detected(tmp_path: Path) -> None:
    async with open_store(tmp_path / "h.db") as store:
        worker = await store.register_worker("+911", "Mukul")
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, entry(500, 0))
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, entry(500, 0))
        events = await store.events(worker.id)
    forged = events[1].model_copy(update={"payload": entry(500, 500)})
    assert first_broken([events[0], forged, events[2]]) == forged.seq


def test_inr_uses_indian_grouping() -> None:
    assert [inr(n) for n in (500, 7700, 150000, 12345678)] == [
        "₹500",
        "₹7,700",
        "₹1,50,000",
        "₹1,23,45,678",
    ]


async def test_unchecked_finds_entries_without_a_verdict(tmp_path: Path) -> None:
    async with open_store(tmp_path / "h.db") as store:
        worker = await store.register_worker("+911", "Mukul")
        checked = await store.append(
            worker.id, EventType.ENTRY_CONFIRMED, {**entry(500, 0), "said": "Worker: ..."}
        )
        await store.append(worker.id, EventType.ENTRY_VERIFIED, {"entry_hash": checked.hash})
        pending = await store.append(
            worker.id, EventType.ENTRY_CONFIRMED, {**entry(600, 0), "said": "Worker: ..."}
        )
        await store.append(worker.id, EventType.ENTRY_CONFIRMED, {**entry(500, 0), "said": ""})
        events = await store.events(worker.id)
    assert [e.hash for e in unchecked(events)] == [pending.hash]
