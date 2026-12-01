import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest

from beacon.stats.cursor import decode_cursor, encode_cursor
from beacon.stats.ranges import RangeError, snap

IST = timezone(timedelta(hours=5, minutes=30))


def test_daily_ranges_snap_outwards_to_whole_utc_days() -> None:
    start, end = snap(
        datetime(2026, 11, 3, 10, 30, tzinfo=UTC), datetime(2026, 11, 4, 1, tzinfo=UTC), "day"
    )
    assert (start, end) == (datetime(2026, 11, 3, tzinfo=UTC), datetime(2026, 11, 5, tzinfo=UTC))


def test_aligned_ranges_are_unchanged_and_other_timezones_are_converted() -> None:
    start = datetime(2026, 11, 3, 5, 30, tzinfo=IST)  # = 00:00 UTC
    end = datetime(2026, 11, 3, 6, 30, tzinfo=IST)  # = 01:00 UTC
    assert snap(start, end, "hour") == (
        datetime(2026, 11, 3, 0, tzinfo=UTC),
        datetime(2026, 11, 3, 1, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("days", "interval", "ok"),
    [(31, "hour", True), (32, "hour", False), (730, "day", True), (731, "day", False)],
)
def test_range_caps(days: int, interval: str, ok: bool) -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=days)
    if ok:
        snap(start, end, interval)  # type: ignore[arg-type]
    else:
        with pytest.raises(RangeError, match="too large"):
            snap(start, end, interval)  # type: ignore[arg-type]


def test_empty_or_reversed_ranges_are_rejected() -> None:
    moment = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(RangeError, match="earlier"):
        snap(moment, moment, "day")


def test_cursor_round_trip() -> None:
    ts, event_id = datetime(2026, 11, 3, 10, 15, 0, 123456, tzinfo=UTC), uuid.uuid4()
    cursor = encode_cursor(ts, event_id)
    assert "=" not in cursor
    assert decode_cursor(cursor) == (ts, event_id)


@pytest.mark.parametrize("cursor", ["", "!!!", "e30", "bm90LWpzb24", encode_cursor.__name__])
def test_invalid_cursors_are_rejected(cursor: str) -> None:
    with pytest.raises(ValueError, match="invalid cursor"):
        decode_cursor(cursor)


def test_cursor_without_timezone_is_rejected() -> None:
    naive = encode_cursor(datetime(2026, 1, 1), uuid.uuid4())
    with pytest.raises(ValueError, match="invalid cursor"):
        decode_cursor(naive)
