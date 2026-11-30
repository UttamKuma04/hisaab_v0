"""The whole reminder, with real audio through LiveKit Cloud.

    uv run hisaab-agent dev                  # in one terminal
    uv run python scripts/sim_reminder.py    # in another   (--any-hour outside 10:00-19:00 IST)

    uv run python scripts/sim_reminder.py --dial +91XXXXXXXXXX
        Real dial: the simulated worker gives this number, and the reminder rings it through
        the SIP trunk; you answer as the contractor. The number must be on DIAL_ALLOWLIST.

1. The worker calls in and asks Hisaab to remind Raju, gives his number, and agrees.
2. The reminder is placed into a fresh room without dialling (no SIP trunk needed), and a
   simulated contractor answers it with a promise, then confirms the readback.
3. The worker calls again and hears what the contractor said.
Finally prints the reminder's events from the worker's chain, including Claude's check.
"""

import argparse
import asyncio
import os
import uuid
from datetime import UTC, datetime

from simlib import converse

from hisaab.domain.models import EventType
from hisaab.ledger.store import open_store
from hisaab.reminder import case
from hisaab.reminder.dispatch import place
from hisaab.settings import get_settings

WORKER_ASKS = [
    "राजू को याद दिला दो, पैसे नहीं दिए",
    "नौ आठ सात छह पाँच, चार तीन दो एक शून्य",
    "हाँ, कॉल कर दो",
]
CONTRACTOR_SAYS = ["हाँ भाई, अगले शनिवार तक दे दूँगा पूरे पैसे", "हाँ, सही है"]
REMINDER_EVENTS = {
    EventType.REMINDER_REQUESTED,
    EventType.REMINDER_PLACED,
    EventType.CONTRACTOR_RESPONDED,
    EventType.CONTRACTOR_RESPONSE_CHECKED,
    EventType.WORKER_INFORMED,
}
IN_HOURS = datetime(2026, 1, 1, 6, 30, tzinfo=UTC)  # 12:00 IST, for --any-hour


async def real_dial(phone: str, contractor: str, said_as: str) -> None:
    """Steps 1-3 with a real phone: the agent's own wrap-up places the call."""
    settings = get_settings()
    if not settings.sip_outbound_trunk_id or not settings.may_dial(phone):
        raise SystemExit(f"{phone} needs SIP_OUTBOUND_TRUNK_ID and to be on DIAL_ALLOWLIST")
    async with open_store(settings.db_path) as store:
        worker = await store.worker_by_phone(settings.demo_phone)
        assert worker is not None, "run scripts/seed_demo.py first"
        known = case.known_phone(await store.events(worker.id), contractor)
        if known and known != phone:
            raise SystemExit(f"{contractor} has another number (…{known[-4:]}); reset the demo")

    spoken = " ".join(phone.removeprefix("+91"))
    print("── 1. the worker asks for a reminder ──")
    await converse(
        f"hisaab-sim-{uuid.uuid4().hex[:6]}",
        "worker",
        [f"{said_as} को याद दिला दो, पैसे नहीं दिए", spoken, "हाँ, कॉल कर दो"],
        dispatch_metadata="",
    )
    print(f"\n── 2. …{phone[-4:]} should ring now; answer as {contractor} ──")
    ended = {EventType.CONTRACTOR_CALL_ENDED, EventType.REMINDER_UNANSWERED}
    for _ in range(120):  # up to 6 minutes
        await asyncio.sleep(3)
        async with open_store(settings.db_path) as store:
            if any(e.type in ended for e in await store.events(worker.id)):
                break
    await asyncio.sleep(10)  # Claude re-reads the call

    print("\n── 3. the worker calls again ──")
    await converse(f"hisaab-sim-{uuid.uuid4().hex[:6]}", "worker", [], dispatch_metadata="")
    await print_chain(worker.id)


async def print_chain(worker_id: str) -> None:
    async with open_store(get_settings().db_path) as store:
        print("\n── the worker's chain ──")
        for e in await store.events(worker_id):
            if e.type in REMINDER_EVENTS | {EventType.REMINDER_UNANSWERED}:
                detail = (
                    e.payload.get("response") or e.payload.get("status") or e.payload.get("reason")
                )
                print(f"  {e.type:<30} {e.hash[:12]}  {detail or ''}")


async def main(any_hour: bool) -> None:
    settings = get_settings()

    print("── 1. the worker asks for a reminder ──")
    await converse(
        f"hisaab-sim-{uuid.uuid4().hex[:6]}", "worker", WORKER_ASKS, dispatch_metadata=""
    )
    await asyncio.sleep(4)  # the agent's wrap-up writes the request's after-call events

    async with open_store(settings.db_path) as store:
        worker = await store.worker_by_phone(settings.demo_phone)
        assert worker is not None, "run scripts/seed_demo.py first"
        pending = case.pending(await store.events(worker.id))
        if not pending:
            print("no reminder was booked; see the agent log")
            return
        room = await place(
            settings, store, worker, pending[-1], dial=False, now=IN_HOURS if any_hour else None
        )

    print("\n── 2. the contractor answers ──")
    await converse(room, "contractor", CONTRACTOR_SAYS)
    await asyncio.sleep(10)  # Claude re-reads the contractor call

    print("\n── 3. the worker calls again ──")
    await converse(f"hisaab-sim-{uuid.uuid4().hex[:6]}", "worker", [], dispatch_metadata="")

    await print_chain(worker.id)


if __name__ == "__main__":
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    parser = argparse.ArgumentParser()
    parser.add_argument("--any-hour", action="store_true", help="simulate inside calling hours")
    parser.add_argument("--dial", metavar="+91XXXXXXXXXX", help="really ring this number")
    parser.add_argument("--contractor", default="Raju", help="as seeded (seed_demo.py)")
    parser.add_argument("--said-as", default="राजू", help="the name as the worker says it")
    args = parser.parse_args()
    if args.dial:
        asyncio.run(real_dial(args.dial, args.contractor, args.said_as))
    else:
        asyncio.run(main(args.any_hour))
