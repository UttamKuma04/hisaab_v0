"""What happens once the call has ended: keep the transcript, then check every entry.

Checks also run as a sweep (`uv run hisaab-recheck`): any confirmed entry without a verdict
is checked from the transcript stored on the entry itself, so a worker process that dies
mid-check (a crash, a deploy) never leaves an entry silently unchecked.
"""

import asyncio
import logging

from hisaab.agent.call import DailyLogCall
from hisaab.domain.models import Event, EventType, WorkEntry
from hisaab.ledger.ledger import Ledger, open_ledger
from hisaab.reminder.script import ReminderCall
from hisaab.settings import get_settings
from hisaab.understand.verify import Verifier

logger = logging.getLogger(__name__)

CHECKED = (EventType.ENTRY_VERIFIED, EventType.ENTRY_NEEDS_REVIEW)


async def after_call(call: DailyLogCall, verifier: Verifier, call_id: str) -> None:
    if call.worker is None:
        return
    transcript = call.transcript_text()
    await call.store.append(
        call.worker.id,
        EventType.CALL_ENDED,
        {"call_id": call_id, "transcript": transcript, "entries": len(call.confirmed)},
    )
    for entry, entry_hash in call.confirmed:
        await check_entry(call.store, verifier, call.worker.id, entry, entry_hash, transcript)


async def after_reminder(call: ReminderCall, verifier: Verifier, call_id: str) -> None:
    """Keep the contractor call's transcript, note silence, and have Claude re-read answers."""
    worker_id, transcript = call.worker.id, call.transcript_text()
    await call.store.append(
        worker_id,
        EventType.CONTRACTOR_CALL_ENDED,
        {"reminder_hash": call.reminder_hash, "call_id": call_id, "transcript": transcript},
    )
    if not call.responded:
        await call.store.append(
            worker_id,
            EventType.REMINDER_UNANSWERED,
            {
                "reminder_hash": call.reminder_hash,
                "outcome": "no_reply",  # they picked up; nothing we could use was heard
                "reason": "picked up, but the call ended without an answer",
            },
        )
        return
    for response, response_hash in call.responded:
        try:
            verdict = await verifier.check_response(response, transcript, call.today)
        except Exception as error:
            logger.exception("verify_failed")
            payload = {"status": "needs_review", "note": f"Check failed: {type(error).__name__}"}
        else:
            if verdict is None:
                payload = {"status": "needs_review", "note": "No verdict; review by hand."}
            else:
                status = "verified" if verdict.matches_record else "needs_review"
                payload = {"status": status, **verdict.model_dump()}
        await call.store.append(
            worker_id,
            EventType.CONTRACTOR_RESPONSE_CHECKED,
            {"response_hash": response_hash, **payload},
        )
        logger.info("response_checked", extra={"status": payload["status"]})


async def check_entry(
    store: Ledger,
    verifier: Verifier,
    worker_id: str,
    entry: WorkEntry,
    entry_hash: str,
    transcript: str,
) -> None:
    try:
        verdict = await verifier.check(entry, transcript)
    except Exception as error:  # a failed check is a review, never a silent pass
        logger.exception("verify_failed")
        status, payload = "needs_review", {"note": f"Check failed: {type(error).__name__}"}
    else:
        status, payload = verdict.status, verdict.model_dump()
    event_type = EventType.ENTRY_VERIFIED if status == "verified" else EventType.ENTRY_NEEDS_REVIEW
    await store.append(worker_id, event_type, {"entry_hash": entry_hash, **payload})
    logger.info("entry_checked", extra={"status": status, "entry_hash": entry_hash[:12]})


def unchecked(events: list[Event]) -> list[Event]:
    """Confirmed entries that carry a transcript but have no verdict yet."""
    done = {e.payload["entry_hash"] for e in events if e.type in CHECKED}
    return [
        e
        for e in events
        if e.type is EventType.ENTRY_CONFIRMED and e.hash not in done and e.payload.get("said")
    ]


async def recheck(store: Ledger, verifier: Verifier) -> int:
    count = 0
    for worker in await store.workers():
        for event in unchecked(await store.events(worker.id)):
            entry = WorkEntry.model_validate(event.payload["entry"])
            await check_entry(store, verifier, worker.id, entry, event.hash, event.payload["said"])
            count += 1
    return count


async def _sweep() -> None:
    settings = get_settings()
    async with open_ledger(settings) as store:
        print(f"checked {await recheck(store, Verifier(settings))} unchecked entries")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_sweep())
