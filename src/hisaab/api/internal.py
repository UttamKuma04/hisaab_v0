"""The ledger over HTTP, for the deployed agent only (service token). Mirrors `Ledger`."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from hisaab.api.auth import require_service
from hisaab.domain.models import EventType
from hisaab.ledger.store import Store

router = APIRouter(prefix="/internal", dependencies=[Depends(require_service)])


class NewWorker(BaseModel):
    phone: str
    name: str
    language: str = "hi"


class NewEvent(BaseModel):
    type: EventType
    payload: dict[str, Any]


def _store(request: Request) -> Store:
    return request.app.state.store


@router.get("/workers")
async def workers(request: Request) -> list[dict[str, Any]]:
    return [w.model_dump() for w in await _store(request).workers()]


@router.get("/workers/by-phone")
async def worker_by_phone(phone: str, request: Request) -> dict[str, Any]:
    worker = await _store(request).worker_by_phone(phone)
    if worker is None:
        raise HTTPException(404, "no such worker")
    return worker.model_dump()


@router.get("/workers/{worker_id}")
async def worker(worker_id: str, request: Request) -> dict[str, Any]:
    found = await _store(request).worker(worker_id)
    if found is None:
        raise HTTPException(404, "no such worker")
    return found.model_dump()


@router.post("/workers")
async def register_worker(body: NewWorker, request: Request) -> dict[str, Any]:
    store = _store(request)
    existing = await store.worker_by_phone(body.phone)
    worker = existing or await store.register_worker(body.phone, body.name, body.language)
    return worker.model_dump()


@router.post("/workers/{worker_id}/events")
async def append(worker_id: str, body: NewEvent, request: Request) -> dict[str, Any]:
    store = _store(request)
    if await store.worker(worker_id) is None:
        raise HTTPException(404, "no such worker")
    event = await store.append(worker_id, body.type, body.payload)
    return event.model_dump(mode="json")


@router.get("/workers/{worker_id}/events")
async def events(worker_id: str, request: Request) -> list[dict[str, Any]]:
    return [e.model_dump(mode="json") for e in await _store(request).events(worker_id)]
