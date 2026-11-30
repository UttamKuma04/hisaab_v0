"""The public demo: a browser joins a LiveKit room as the demo worker and talks to the agent.

No login: anyone with the link can try it, so it is rate-limited per address, tokens are short,
and the only record it can touch is the demo worker's.
"""

import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from livekit import api

from hisaab.documents.paper import IST
from hisaab.documents.registration import render_packet
from hisaab.haq.progress import standing
from hisaab.ledger.balances import balances
from hisaab.ledger.store import Store
from hisaab.reminder import case
from hisaab.settings import get_settings

router = APIRouter(prefix="/api/talk")

CALLS_PER_HOUR = 20
TOKEN_MINUTES = 15
_recent: dict[str, deque[float]] = defaultdict(deque)


def _allow(address: str) -> bool:
    now, window = time.time(), _recent[address]
    while window and window[0] < now - 3600:
        window.popleft()
    if len(window) >= CALLS_PER_HOUR:
        return False
    window.append(now)
    return True


def _client_address(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "?")


def voice_ready() -> bool:
    """Calls need a LiveKit project; everything else works without one."""
    s = get_settings()
    return bool(
        s.livekit_url
        and s.livekit_api_key.get_secret_value()
        and s.livekit_api_secret.get_secret_value()
    )


@router.post("/start")
async def start(request: Request) -> dict[str, str]:
    """A fresh room with the agent dispatched into it, and a token to join as the worker."""
    if not voice_ready():
        raise HTTPException(
            503,
            "Voice calls are not set up on this server: add the LiveKit, Sarvam and Cartesia "
            "keys from .env.example and run the agent.",
        )
    if not _allow(_client_address(request)):
        raise HTTPException(429, "Too many demo calls from here; try again in a while.")
    settings = get_settings()
    key = settings.livekit_api_key.get_secret_value()
    secret = settings.livekit_api_secret.get_secret_value()
    room = f"hisaab-talk-{uuid.uuid4().hex[:10]}"
    async with api.LiveKitAPI(settings.livekit_url, key, secret) as lk:
        await lk.room.create_room(api.CreateRoomRequest(name=room, empty_timeout=60))
        await lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(agent_name=settings.agent_name, room=room)
        )
    token = (
        api.AccessToken(key, secret)
        .with_identity(f"web-{uuid.uuid4().hex[:8]}")
        .with_name("Demo worker")
        .with_ttl(timedelta(minutes=TOKEN_MINUTES))
        .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True))
        .to_jwt()
    )
    return {"url": settings.public_livekit_url or settings.livekit_url, "token": token}


@router.get("/ledger")
async def demo_ledger(request: Request) -> dict[str, Any]:
    """The demo worker's balance, for the strip under the call panel."""
    store: Store = request.app.state.store
    settings = get_settings()
    worker = await store.worker_by_phone(settings.demo_phone)
    if worker is None:
        return {"worker": None, "owing": [], "voice_ready": voice_ready()}
    events = await store.events(worker.id)
    return {
        "voice_ready": voice_ready(),
        "worker": {"name": worker.name, "phone": worker.phone},
        "owing": [
            {"contractor": b.contractor_name, "owed": b.owed, "days": b.days}
            for b in balances(events)
            if b.owed > 0
        ],
        "haq": standing(events, datetime.now(IST).date()).summary(),
        "calls_left": {
            b.contractor_name: case.calls_left(events, b.contractor_name)
            for b in case.owing(events)
        },
    }


@router.get("/packet", response_class=HTMLResponse)
async def demo_packet(request: Request) -> str:
    """The demo worker's registration packet (demo data only; real workers' need a partner)."""
    store: Store = request.app.state.store
    worker = await store.worker_by_phone(get_settings().demo_phone)
    if worker is None:
        raise HTTPException(404, "no demo worker")
    events = await store.events(worker.id)
    today = datetime.now(IST).date()
    return render_packet(worker, events, standing(events, today), today)
