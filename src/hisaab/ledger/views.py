"""Read-side facts shared by the console and the case file. Pure functions over events."""

from typing import Any

from hisaab.domain.models import ContractorResponse, Event, EventType
from hisaab.ledger.balances import contractor_key


def entry_checks(events: list[Event]) -> dict[str, dict[str, str]]:
    """entry hash -> its latest check: verified, needs_review (with why) or reviewed."""
    checks: dict[str, dict[str, str]] = {}
    for e in events:
        ref = str(e.payload.get("entry_hash", ""))
        if e.type is EventType.ENTRY_VERIFIED:
            checks[ref] = {"status": "verified", "note": str(e.payload.get("note", ""))}
        elif e.type is EventType.ENTRY_NEEDS_REVIEW:
            checks[ref] = {"status": "needs_review", "note": str(e.payload.get("note", ""))}
        elif e.type is EventType.ENTRY_REVIEWED:
            checks[ref] = {"status": "reviewed", "note": "Accepted by a caseworker"}
    return checks


def latest_promise(events: list[Event], contractor: str) -> dict[str, Any] | None:
    key = contractor_key(contractor)
    owner = {
        e.hash: e.payload["request"]["contractor_name"]
        for e in events
        if e.type is EventType.REMINDER_REQUESTED
    }
    found = None
    for e in events:
        if e.type is not EventType.CONTRACTOR_RESPONDED:
            continue
        if contractor_key(owner.get(e.payload["reminder_hash"], "")) != key:
            continue
        response = ContractorResponse.model_validate(e.payload["response"])
        found = {
            "kind": response.kind.value,
            "promised_date": response.promised_date.isoformat() if response.promised_date else None,
            "amount": response.amount,
            "confirmed": response.confirmed_by_contractor,
            "reason": response.reason,
        }
    return found
