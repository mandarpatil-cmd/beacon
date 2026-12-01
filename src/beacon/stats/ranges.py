"""Time-range rules for the stats endpoints (pure functions).

Ranges are half-open, [from, to), and are snapped outwards to whole buckets of the data
source being read: hours for `stats_hourly`, UTC days for the daily aggregates. The
snapped range is returned to the caller, so it is always explicit what was counted.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal

type Interval = Literal["hour", "day"]

STEP: dict[Interval, timedelta] = {"hour": timedelta(hours=1), "day": timedelta(days=1)}
MAX_SPAN: dict[Interval, timedelta] = {"hour": timedelta(days=31), "day": timedelta(days=730)}


class RangeError(ValueError):
    pass


def _floor(moment: datetime, interval: Interval) -> datetime:
    moment = moment.astimezone(UTC)
    if interval == "hour":
        return moment.replace(minute=0, second=0, microsecond=0)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def snap(start: datetime, end: datetime, interval: Interval) -> tuple[datetime, datetime]:
    """Validate [start, end) and widen it to whole buckets. Raises RangeError."""
    if start >= end:
        raise RangeError("`from` must be earlier than `to`")
    snapped_start = _floor(start, interval)
    snapped_end = _floor(end, interval)
    if snapped_end < end.astimezone(UTC):
        snapped_end += STEP[interval]
    if snapped_end - snapped_start > MAX_SPAN[interval]:
        raise RangeError(
            f"the range is too large for interval={interval}: "
            f"at most {MAX_SPAN[interval].days} days"
        )
    return snapped_start, snapped_end
