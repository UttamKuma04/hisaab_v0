"""What a partner (helpline, legal aid, labour office) sees and does. Session required."""

import json
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from hisaab.api.auth import require_partner
from hisaab.documents.case_file import render_case_file
from hisaab.documents.paper import IST
from hisaab.documents.registration import render_packet
from hisaab.domain.models import Event, EventType, Worker
from hisaab.haq.progress import standing
from hisaab.ledger.balances import ContractorBalance, balances
from hisaab.ledger.chain import first_broken
from hisaab.ledger.store import Store
from hisaab.ledger.views import entry_checks, latest_promise
from hisaab.reminder import case

router = APIRouter(prefix="/api", dependencies=[Depends(require_partner)])


def _today() -> date:
    return datetime.now(IST).date()


def _store(request: Request) -> Store:
    return request.app.state.store


async def _worker_and_events(request: Request, worker_id: str) -> tuple[Worker, list[Event]]:
    store = _store(request)
    worker = await store.worker(worker_id)
    if worker is None:
        raise HTTPException(404, "no such worker")
    return worker, await store.events(worker_id)


def _contractor_row(b: ContractorBalance, events: list[Event]) -> dict[str, Any]:
    return {
        "contractor": b.contractor_name,
        "phone_tail": (case.known_phone(events, b.contractor_name) or "")[-4:],
        "days": b.days,
        "agreed": b.agreed,
        "paid": b.paid,
        "owed": b.owed,
        "unpaid_days": sum(1 for e in b.entries if e.agreed_rate > e.paid_amount),
        "calls_left": case.calls_left(events, b.contractor_name),
        "latest": latest_promise(events, b.contractor_name),
    }


@router.get("/workers")
async def list_workers(request: Request) -> list[dict[str, Any]]:
    store = _store(request)
    out = []
    for worker in await store.workers():
        events = await store.events(worker.id)
        owing = case.owing(events)
        checks = entry_checks(events)
        out.append(
            {
                **worker.model_dump(),
                "owed": sum(b.owed for b in owing),
                "contractors": len(owing),
                "to_review": sum(1 for c in checks.values() if c["status"] == "needs_review"),
                "board_days": standing(events, _today()).days,
            }
        )
    return sorted(out, key=lambda w: w["owed"], reverse=True)


@router.get("/workers/{worker_id}")
async def worker_detail(worker_id: str, request: Request) -> dict[str, Any]:
    worker, events = await _worker_and_events(request, worker_id)
    checks = entry_checks(events)
    contractors = [_contractor_row(b, events) for b in balances(events)]
    entries = []
    for e in events:
        if e.type is not EventType.ENTRY_CONFIRMED:
            continue
        check = checks.get(e.hash)
        if check is None:
            check = {"status": "demo" if e.payload.get("seeded") else "checking", "note": ""}
        entries.append(
            {
                "hash": e.hash,
                "logged_at": e.created_at.isoformat(),
                "entry": e.payload["entry"],
                "said": e.payload.get("said", ""),
                "check": check,
            }
        )
    registered = next((e for e in events if e.type is EventType.WORKER_REGISTERED), None)
    return {
        "worker": worker.model_dump(),
        "registered_at": registered.created_at.isoformat() if registered else None,
        "chain_intact": first_broken(events) is None,
        "event_count": len(events),
        "threatened": case.threatened(events),
        "contractors": contractors,
        "reminders": case.timeline(events),
        "haq": standing(events, _today()).summary(),
        "entries": entries[::-1],
    }


@router.post("/workers/{worker_id}/entries/{entry_hash}/reviewed")
async def mark_reviewed(worker_id: str, entry_hash: str, request: Request) -> dict[str, str]:
    worker, events = await _worker_and_events(request, worker_id)
    if not any(e.hash == entry_hash and e.type is EventType.ENTRY_CONFIRMED for e in events):
        raise HTTPException(404, "no such entry")
    event = await _store(request).append(
        worker.id, EventType.ENTRY_REVIEWED, {"entry_hash": entry_hash, "by": "partner"}
    )
    return {"hash": event.hash}


@router.get("/workers/{worker_id}/export")
async def export(worker_id: str, request: Request) -> Response:
    """The whole chain as JSON: anyone can re-hash it to check nothing was changed."""
    worker, events = await _worker_and_events(request, worker_id)
    body = {
        "worker": worker.model_dump(),
        "chain_intact": first_broken(events) is None,
        "events": [e.model_dump(mode="json") for e in events],
    }
    return Response(
        json.dumps(body, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="hisaab-{worker.id}.json"'},
    )


@router.get("/workers/{worker_id}/casefile", response_class=HTMLResponse)
async def case_file(worker_id: str, contractor: str, request: Request) -> str:
    worker, events = await _worker_and_events(request, worker_id)
    return render_case_file(worker, contractor, events)


@router.get("/workers/{worker_id}/packet", response_class=HTMLResponse)
async def packet(worker_id: str, request: Request) -> str:
    worker, events = await _worker_and_events(request, worker_id)
    today = _today()
    return render_packet(worker, events, standing(events, today), today)
