"""Placing reminder calls: a room, the agent dispatched into it, and (with a trunk) a dial-out.

    uv run hisaab-remind      # place every reminder that is due, if a SIP trunk is configured

The agent itself dials the contractor once it is in the room (agent/worker.py), the usual
LiveKit outbound pattern, so a busy or unanswered phone is seen and recorded by the call.
"""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime

from livekit import api

from hisaab.domain.models import Event, EventType, Worker
from hisaab.ledger.ledger import Ledger, open_ledger
from hisaab.reminder import case
from hisaab.reminder.policy import next_opening, within_window
from hisaab.settings import Settings, get_settings

REMINDER_FLOW = "reminder"

logger = logging.getLogger(__name__)


class OutsideCallingHoursError(RuntimeError):
    pass


class NotAllowedToDialError(RuntimeError):
    pass


def reminder_metadata(worker_id: str, reminder_hash: str, dial: bool) -> str:
    """Only ids travel in the dispatch; the agent reads the request from the store."""
    meta = {"flow": REMINDER_FLOW, "worker_id": worker_id, "reminder_hash": reminder_hash}
    return json.dumps({**meta, "dial": dial})


async def place(
    settings: Settings,
    store: Ledger,
    worker: Worker,
    reminder: Event,
    *,
    dial: bool,
    now: datetime | None = None,
) -> str:
    """Start the reminder call; returns the room it runs in."""
    phone = case.request_of([reminder], reminder.hash).contractor_phone
    if dial and not settings.may_dial(phone):
        raise NotAllowedToDialError(f"…{phone[-4:]} is not on DIAL_ALLOWLIST")
    in_hours = within_window(now or datetime.now(UTC))
    if not in_hours and not (dial and settings.ignores_calling_hours(phone)):
        raise OutsideCallingHoursError(f"next allowed at {next_opening(now or datetime.now(UTC))}")
    room = f"hisaab-remind-{uuid.uuid4().hex[:8]}"
    key = settings.livekit_api_key.get_secret_value()
    secret = settings.livekit_api_secret.get_secret_value()
    async with api.LiveKitAPI(settings.livekit_url, key, secret) as lk:
        await lk.room.create_room(api.CreateRoomRequest(name=room, empty_timeout=120))
        await lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(
                agent_name=settings.agent_name,
                room=room,
                metadata=reminder_metadata(worker.id, reminder.hash, dial),
            )
        )
    await store.append(
        worker.id, EventType.REMINDER_PLACED, {"reminder_hash": reminder.hash, "room": room}
    )
    return room


async def place_due(settings: Settings, store: Ledger, now: datetime | None = None) -> list[str]:
    """Every reminder asked for and not yet placed, if calls are allowed right now."""
    if not settings.sip_outbound_trunk_id:
        return []
    in_hours = within_window(now or datetime.now(UTC))
    rooms = []
    for worker in await store.workers():
        for reminder in dialable(settings, case.pending(await store.events(worker.id))):
            phone = case.request_of([reminder], reminder.hash).contractor_phone
            if in_hours or settings.ignores_calling_hours(phone):
                rooms.append(await place(settings, store, worker, reminder, dial=True, now=now))
    return rooms


def dialable(settings: Settings, reminders: list[Event]) -> list[Event]:
    """The reminders whose number may ring here; the rest wait (and are logged)."""
    allowed = []
    for reminder in reminders:
        phone = case.request_of([reminder], reminder.hash).contractor_phone
        if settings.may_dial(phone):
            allowed.append(reminder)
        else:
            logger.warning("dial_not_allowed", extra={"phone_tail": phone[-4:]})
    return allowed


async def _sweep() -> None:
    settings = get_settings()
    if not settings.sip_outbound_trunk_id:
        print(
            "No SIP_OUTBOUND_TRUNK_ID set, so no real calls can be placed. "
            "To try a reminder without a phone line: uv run python scripts/sim_reminder.py"
        )
        return
    async with open_ledger(settings) as store:
        rooms = await place_due(settings, store)
    if not within_window(datetime.now(UTC)):
        print(f"Outside calling hours; next window opens {next_opening(datetime.now(UTC))}")
    print(f"placed {len(rooms)} reminder calls")


def main() -> None:
    asyncio.run(_sweep())
