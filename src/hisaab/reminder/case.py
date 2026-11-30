"""Facts about a worker's reminders, read from their event log. Pure functions, no I/O."""

from dataclasses import dataclass

from hisaab.domain.models import (
    ContractorResponse,
    Event,
    EventType,
    ReminderRequest,
    ResponseKind,
)
from hisaab.ledger.balances import ContractorBalance, balances, contractor_key

# The most calls we make to one contractor for one worker. More than this stops being a
# reminder and starts being harassment, which also puts the worker at risk.
MAX_CONTRACTOR_CALLS = 2


@dataclass(frozen=True)
class News:
    """Something the worker hasn't been told yet about a reminder."""

    event_hash: str
    contractor_name: str
    kind: str  # a ResponseKind value, or "no_pickup" / "no_reply"
    response: ContractorResponse | None


def owing(events: list[Event]) -> list[ContractorBalance]:
    return [b for b in balances(events) if b.owed > 0]


def find_contractor(events: list[Event], said: str) -> ContractorBalance | None:
    """The owing contractor whose name appears in what the worker said."""
    words = said.lower()
    for balance in owing(events):
        if contractor_key(balance.contractor_name) in words:
            return balance
    return None


def request_for(balance: ContractorBalance, phone: str) -> ReminderRequest:
    days = sorted(e.work_date for e in balance.entries if e.agreed_rate > e.paid_amount)
    return ReminderRequest(
        contractor_name=balance.contractor_name,
        contractor_phone=phone,
        owed=balance.owed,
        days=len(days),
        first_day=days[0],
        last_day=days[-1],
    )


def requests_to(events: list[Event], contractor_name: str) -> list[Event]:
    key = contractor_key(contractor_name)
    return [
        e
        for e in events
        if e.type is EventType.REMINDER_REQUESTED
        and contractor_key(e.payload["request"]["contractor_name"]) == key
    ]


def calls_left(events: list[Event], contractor_name: str) -> int:
    return max(MAX_CONTRACTOR_CALLS - len(requests_to(events, contractor_name)), 0)


def known_phone(events: list[Event], contractor_name: str) -> str | None:
    """The contractor's number, if the worker gave it before (in an entry or a reminder)."""
    key = contractor_key(contractor_name)
    for e in reversed(events):
        if e.type is EventType.REMINDER_REQUESTED:
            request = e.payload["request"]
            if contractor_key(request["contractor_name"]) == key:
                return request["contractor_phone"]
        if e.type is EventType.ENTRY_CONFIRMED:
            entry = e.payload["entry"]
            if contractor_key(entry["contractor_name"]) == key and entry.get("contractor_phone"):
                return entry["contractor_phone"]
    return None


def pending(events: list[Event]) -> list[Event]:
    """Reminders the worker asked for that have not been placed yet."""
    placed = {e.payload["reminder_hash"] for e in events if e.type is EventType.REMINDER_PLACED}
    return [e for e in events if e.type is EventType.REMINDER_REQUESTED and e.hash not in placed]


def request_of(events: list[Event], reminder_hash: str) -> ReminderRequest:
    for e in events:
        if e.type is EventType.REMINDER_REQUESTED and e.hash == reminder_hash:
            return ReminderRequest.model_validate(e.payload["request"])
    raise LookupError(f"no reminder {reminder_hash[:12]}")


def news(events: list[Event]) -> list[News]:
    """Answers (or silences) from contractors the worker hasn't heard about yet."""
    told = {e.payload["about"] for e in events if e.type is EventType.WORKER_INFORMED}
    names = {
        e.hash: e.payload["request"]["contractor_name"]
        for e in events
        if e.type is EventType.REMINDER_REQUESTED
    }
    out: list[News] = []
    for e in events:
        if e.hash in told:
            continue
        if e.type is EventType.CONTRACTOR_RESPONDED:
            response = ContractorResponse.model_validate(e.payload["response"])
            name = names.get(e.payload["reminder_hash"], "")
            out.append(News(e.hash, name, response.kind.value, response))
        elif e.type is EventType.REMINDER_UNANSWERED:
            outcome = e.payload.get("outcome", "no_pickup")
            out.append(News(e.hash, names.get(e.payload["reminder_hash"], ""), outcome, None))
    return out


def threatened(events: list[Event]) -> bool:
    return any(
        e.type is EventType.CONTRACTOR_RESPONDED
        and e.payload["response"]["kind"] == ResponseKind.THREAT
        for e in events
    )


def timeline(events: list[Event]) -> list[dict[str, object]]:
    """Each reminder with what became of it, newest first, for the console and the case file."""
    out: list[dict[str, object]] = []
    for request_event in (e for e in events if e.type is EventType.REMINDER_REQUESTED):
        h = request_event.hash
        request = request_event.payload["request"]
        row: dict[str, object] = {
            "asked_at": request_event.created_at.isoformat(),
            "contractor": request["contractor_name"],
            "phone": f"…{request['contractor_phone'][-4:]}",
            "owed": request["owed"],
            "status": "waiting",
            "hash": h,
        }
        for e in events:
            ref = e.payload.get("reminder_hash")
            if e.type is EventType.REMINDER_PLACED and ref == h:
                row.update(status="called", called_at=e.created_at.isoformat())
            elif e.type is EventType.REMINDER_UNANSWERED and ref == h:
                row.update(status="no answer", reason=e.payload.get("reason"))
            elif e.type is EventType.CONTRACTOR_RESPONDED and ref == h:
                row.update(
                    status="answered",
                    response=e.payload["response"],
                    said=e.payload.get("said"),
                    response_hash=e.hash,
                )
            elif e.type is EventType.CONTRACTOR_RESPONSE_CHECKED and e.payload.get(
                "response_hash"
            ) == row.get("response_hash"):
                row.update(check=e.payload.get("status"), check_note=e.payload.get("note"))
        out.append(row)
    return out[::-1]
