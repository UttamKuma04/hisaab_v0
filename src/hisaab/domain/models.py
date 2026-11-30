"""What Hisaab knows about: workers, contractors, a day's work, and the events that record them."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

Rupees = int


class EventType(StrEnum):
    WORKER_REGISTERED = "worker.registered"
    ENTRY_CONFIRMED = "entry.confirmed"
    ENTRY_VERIFIED = "entry.verified"
    ENTRY_NEEDS_REVIEW = "entry.needs_review"
    ENTRY_REVIEWED = "entry.reviewed"  # a partner looked at a flagged entry and accepted it
    CALL_ENDED = "call.ended"
    # The contractor reminder: asked for by the worker, placed, answered (or not), checked,
    # and finally told to the worker. All in the worker's chain: it is their case.
    REMINDER_REQUESTED = "reminder.requested"
    REMINDER_PLACED = "reminder.placed"
    REMINDER_UNANSWERED = "reminder.unanswered"
    CONTRACTOR_RESPONDED = "contractor.responded"
    CONTRACTOR_CALL_ENDED = "contractor.call_ended"
    CONTRACTOR_RESPONSE_CHECKED = "contractor.response_checked"
    WORKER_INFORMED = "worker.informed"
    # Haq: what the worker told us about themselves for welfare-board registration.
    PROFILE_UPDATED = "profile.updated"


class Worker(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    phone: str
    name: str
    language: str = "hi"


class WorkDraft(BaseModel):
    """A day's work as heard so far. Every field may still be missing."""

    work_date: date | None = None
    place: str | None = None
    work: str | None = None
    contractor_name: str | None = None
    contractor_phone: str | None = None
    agreed_rate: Rupees | None = Field(default=None, ge=0)
    paid_amount: Rupees | None = Field(default=None, ge=0)

    def merged(self, update: "WorkDraft") -> "WorkDraft":
        """This draft with every field the update actually says replacing the old value."""
        return self.model_copy(update=update.model_dump(exclude_none=True))

    def missing(self) -> list[str]:
        """Fields a confirmed entry cannot do without, in the order we ask for them."""
        required = ("contractor_name", "agreed_rate", "paid_amount")
        return [name for name in required if getattr(self, name) is None]


class WorkEntry(BaseModel):
    """A day's work the worker has confirmed by voice."""

    model_config = ConfigDict(frozen=True)

    work_date: date
    contractor_name: str
    agreed_rate: Rupees = Field(ge=0)
    paid_amount: Rupees = Field(ge=0)
    place: str | None = None
    work: str | None = None
    contractor_phone: str | None = None

    @property
    def owed(self) -> Rupees:
        return max(self.agreed_rate - self.paid_amount, 0)

    @classmethod
    def from_draft(cls, draft: WorkDraft, today: date) -> "WorkEntry":
        if draft.missing():
            raise ValueError(f"draft is missing {draft.missing()}")
        return cls(
            work_date=draft.work_date or today,
            contractor_name=draft.contractor_name or "",
            agreed_rate=draft.agreed_rate or 0,
            paid_amount=draft.paid_amount or 0,
            place=draft.place,
            work=draft.work,
            contractor_phone=draft.contractor_phone,
        )


class Event(BaseModel):
    """One immutable fact, chained to the worker's previous event by hash."""

    model_config = ConfigDict(frozen=True)

    seq: int
    worker_id: str
    type: EventType
    payload: dict[str, Any]
    created_at: datetime
    prev_hash: str
    hash: str


class ReminderRequest(BaseModel):
    """What the worker agreed we may say to the contractor, frozen at the moment they agreed."""

    model_config = ConfigDict(frozen=True)

    contractor_name: str
    contractor_phone: str
    owed: Rupees = Field(gt=0)
    days: int = Field(gt=0)
    first_day: date
    last_day: date


class ResponseKind(StrEnum):
    PROMISE = "promise"  # will pay, by a date
    DISPUTE = "dispute"  # disagrees with the days or the amount
    SAYS_PAID = "says_paid"  # claims the money was already paid
    REFUSES = "refuses"  # won't pay, no reason
    THREAT = "threat"  # threatens or abuses the worker or us
    UNCLEAR = "unclear"  # inaudible or unintelligible
    # Conversation, not answers: never recorded as the contractor's response.
    CLARIFY = "clarify"  # "kya bol rahe ho?", "kaun?", "phir se bolo"
    OFF_TOPIC = "off_topic"  # chit-chat or jokes ("khana kha liya?")


class ContractorResponse(BaseModel):
    kind: ResponseKind
    promised_date: date | None = None
    amount: Rupees | None = Field(default=None, ge=0)
    reason: str | None = None
    confirmed_by_contractor: bool = False
