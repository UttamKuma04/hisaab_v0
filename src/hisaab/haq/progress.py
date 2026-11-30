"""Where a worker stands with the welfare board, read from their own event log.

The work days come from the same confirmed entries the wage record is built from, so the
proof of 90 days is the record the worker kept, day by day, in their own voice.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from hisaab.domain.models import Event, EventType, WorkEntry
from hisaab.haq.board import DELHI, Benefit, Board
from hisaab.ledger.balances import entries

WINDOW = timedelta(days=365)


@dataclass(frozen=True)
class Profile:
    """What the worker has told us about themselves, latest answer wins."""

    age: int | None = None
    children_in_school: bool | None = None
    pregnancy: bool | None = None
    registered: bool = False
    documents: frozenset[str] = field(default_factory=frozenset)

    def tags(self) -> set[str]:
        out = set()
        if self.children_in_school:
            out |= {"children_in_school", "children"}
        if self.pregnancy:
            out.add("pregnancy")
        return out


@dataclass(frozen=True)
class Standing:
    days: int  # distinct days of work in the last 12 months
    needed: int
    profile: Profile
    work_days: tuple[WorkEntry, ...]
    board: Board = DELHI

    @property
    def remaining(self) -> int:
        return max(self.needed - self.days, 0)

    @property
    def has_days(self) -> bool:
        return self.days >= self.needed

    @property
    def age_ok(self) -> bool | None:
        if self.profile.age is None:
            return None
        return self.board.min_age <= self.profile.age <= self.board.max_age

    @property
    def missing_documents(self) -> list[str]:
        # the 90-day certificate is the self-certificate Hisaab prepares from the record
        held = self.profile.documents | ({"work"} if self.has_days else set())
        return [d.id for d in self.board.documents if d.id not in held]

    @property
    def status(self) -> str:
        if self.profile.registered:
            return "registered"
        if not self.has_days:
            return "building_days"
        if self.age_ok is False:
            return "not_eligible_age"
        return "ready_to_register"

    def summary(self) -> dict[str, object]:
        """For the console and the talk page."""
        return {
            "days": self.days,
            "needed": self.needed,
            "status": self.status,
            "age": self.profile.age,
            "children_in_school": self.profile.children_in_school,
            "missing_documents": self.missing_documents,
            "benefits": [
                {"id": b.id, "name": b.name_en, "amount": b.amount_en, "mine": bool(b.applies_when)}
                for b in self.benefits()
            ],
        }

    def benefits(self) -> list[Benefit]:
        """Benefits open from the first year of membership, the ones that fit them first."""
        tags = self.profile.tags()
        open_now = [b for b in self.board.benefits if not b.years_of_membership]
        return [b for b in open_now if b.applies_when & tags] + [
            b for b in open_now if not b.applies_when
        ]


def profile(events: list[Event]) -> Profile:
    values: dict[str, object] = {}
    docs: set[str] = set()
    for e in events:
        if e.type is not EventType.PROFILE_UPDATED:
            continue
        for key, value in e.payload.items():
            if key == "documents":
                docs |= set(value)  # type: ignore[arg-type]
            elif key in {"age", "children_in_school", "pregnancy", "registered"}:
                values[key] = value
    return Profile(
        age=values.get("age"),  # type: ignore[arg-type]
        children_in_school=values.get("children_in_school"),  # type: ignore[arg-type]
        pregnancy=values.get("pregnancy"),  # type: ignore[arg-type]
        registered=bool(values.get("registered", False)),
        documents=frozenset(docs),
    )


def standing(events: list[Event], today: date, board: Board = DELHI) -> Standing:
    """Distinct work days in the last 12 months, one entry per day (the latest)."""
    by_day: dict[date, WorkEntry] = {}
    for entry in entries(events):
        if today - WINDOW < entry.work_date <= today:
            by_day[entry.work_date] = entry
    days = tuple(by_day[d] for d in sorted(by_day))
    return Standing(days=len(days), needed=board.min_days, profile=profile(events), work_days=days)
