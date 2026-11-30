"""When we may call a contractor: daytime, India time, never at night.

TRAI's default-off band for commercial calls is 21:00-10:00; we stay well inside it and stop
at 19:00, so a reminder never lands at a family dinner. Checked when a reminder is booked and
again just before the agent dials.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OPENS = time(10, 0)
CLOSES = time(19, 0)


def within_window(now: datetime) -> bool:
    local = now.astimezone(IST).time()
    return OPENS <= local < CLOSES


def next_opening(now: datetime) -> datetime:
    """The earliest moment at or after `now` when a call is allowed."""
    local = now.astimezone(IST)
    if within_window(local):
        return local
    day = local.date() if local.time() < OPENS else local.date() + timedelta(days=1)
    return datetime.combine(day, OPENS, tzinfo=IST)
