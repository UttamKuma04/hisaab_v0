"""The ledger as the worker hears it: days, agreed, paid and owed, per contractor.

A projection over the event log, so it can always be rebuilt from the facts.
"""

from dataclasses import dataclass, field

from hisaab.domain.models import Event, EventType, Rupees, WorkEntry


@dataclass
class ContractorBalance:
    contractor_name: str
    days: int = 0
    agreed: Rupees = 0
    paid: Rupees = 0
    entries: list[WorkEntry] = field(default_factory=list)

    @property
    def owed(self) -> Rupees:
        return max(self.agreed - self.paid, 0)


def contractor_key(name: str) -> str:
    """Contractor names as spoken vary ("Raju", "raju thekedar"); compare on the core name."""
    words = [w for w in name.lower().split() if w not in {"thekedar", "ठेकेदार", "ji", "जी", "bhai"}]
    return " ".join(words) or name.lower()


def entries(events: list[Event]) -> list[WorkEntry]:
    return [
        WorkEntry.model_validate(e.payload["entry"])
        for e in events
        if e.type is EventType.ENTRY_CONFIRMED
    ]


def balances(events: list[Event]) -> list[ContractorBalance]:
    by_key: dict[str, ContractorBalance] = {}
    for entry in entries(events):
        key = contractor_key(entry.contractor_name)
        balance = by_key.setdefault(key, ContractorBalance(contractor_name=entry.contractor_name))
        balance.days += 1
        balance.agreed += entry.agreed_rate
        balance.paid += entry.paid_amount
        balance.entries.append(entry)
    return sorted(by_key.values(), key=lambda b: b.owed, reverse=True)


def balance_for(events: list[Event], contractor_name: str) -> ContractorBalance | None:
    key = contractor_key(contractor_name)
    return next((b for b in balances(events) if contractor_key(b.contractor_name) == key), None)
