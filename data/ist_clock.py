"""TZ-1: the one place LYNX asks what time it is. The laptop runs in US Central (IST minus 11:30), so its local date is wrong for most of every Indian morning.
"Today" and every stored or displayed LYNX time is IST. A fixed offset, not a zone database: India has no daylight saving.

IST here: run_job stamps, file stamps and data dates. NOT covered: loguru's line times are laptop time (they are for reading only, and a second
loguru patcher would collide with the privacy scrubber's)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def _utcnow() -> datetime:
    """The only clock read here; tests replace it."""
    return datetime.now(timezone.utc)


def now_ist() -> datetime:
    return _utcnow().astimezone(IST)


def today_ist() -> date:
    return now_ist().date()
