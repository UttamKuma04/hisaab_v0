"""Seed the demo worker, Mukul: 89 days of construction work in the last year, 5 of them unpaid.

    uv run python scripts/seed_demo.py [--contractor Uttam]

84 paid days for two other contractors, then the last 5 days for `--contractor` at ₹500/day,
nothing paid. So the demo call that logs today's work is the 90th day: Hisaab says the worker
can now register with the welfare board, while the unpaid ₹2,500 is still there to remind about.

Uses the demo phone number, so a `console` call is answered as Mukul. Safe to re-run: it
does nothing if the demo worker already exists.
"""

import argparse
import asyncio
from datetime import date, timedelta

from hisaab.domain.models import EventType, WorkEntry
from hisaab.ledger.store import open_store
from hisaab.settings import get_settings

UNPAID_DAYS = 5
PAID_DAYS = 84
EARLIER = [  # contractor, site, work, rate: who Mukul worked for before
    ("Raju", "Patel Nagar", "chinai", 550),
    ("Salim", "Kirti Nagar", "plaster", 600),
]


def paid_days(today: date) -> list[date]:
    """PAID_DAYS working days (no Sundays) before the unpaid stretch, oldest first."""
    days, day = [], today - timedelta(days=UNPAID_DAYS + 1)
    while len(days) < PAID_DAYS:
        if day.weekday() != 6:
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]


async def main(contractor: str) -> None:
    settings = get_settings()
    async with open_store(settings.db_path) as store:
        if await store.worker_by_phone(settings.demo_phone):
            print("demo worker already seeded")
            return
        worker = await store.register_worker(settings.demo_phone, "Mukul")
        today = date.today()
        entries = [
            WorkEntry(
                work_date=day,
                contractor_name=name,
                agreed_rate=rate,
                paid_amount=rate,
                place=place,
                work=work,
            )
            for n, day in enumerate(paid_days(today))
            for name, place, work, rate in [EARLIER[0 if n < PAID_DAYS // 2 else 1]]
        ]
        entries += [
            WorkEntry(
                work_date=today - timedelta(days=back),
                contractor_name=contractor,
                agreed_rate=500,
                paid_amount=0,
                place="Shadipur",
                work="chinai",
            )
            for back in range(UNPAID_DAYS, 0, -1)
        ]
        for entry in entries:
            await store.append(
                worker.id,
                EventType.ENTRY_CONFIRMED,
                {"entry": entry.model_dump(mode="json"), "said": "", "seeded": True},
            )
        print(
            f"seeded {worker.name} ({worker.phone}): {len(entries)} days of work, "
            f"{UNPAID_DAYS} unpaid by {contractor}"
        )


parser = argparse.ArgumentParser()
parser.add_argument("--contractor", default="Raju")
asyncio.run(main(parser.parse_args().contractor))
