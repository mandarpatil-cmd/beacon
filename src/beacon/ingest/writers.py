# ruff: noqa: S608  -- SQL is assembled only from module constants (EventRow columns).
"""Four ways to write a batch of events, benchmarked against each other in bench/.

All of them are idempotent on (site_id, event_id, ts) and return how many rows were
actually inserted (duplicates are skipped), except `executemany`, whose driver API does
not report row counts.

They all talk to asyncpg directly (not through SQLAlchemy's statement layer) so the
benchmark compares database strategies, not Python overhead.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import astuple, dataclass, fields
from datetime import datetime

from asyncpg import Connection as AsyncpgConnection
from sqlalchemy.ext.asyncio import AsyncConnection


@dataclass(frozen=True, slots=True)
class EventRow:
    """One enriched event, in `events` column order (received_at uses its default)."""

    ts: datetime
    site_id: uuid.UUID
    event_id: uuid.UUID
    name: str
    path: str
    referrer_host: str | None
    utm_source: str | None
    utm_medium: str | None
    utm_campaign: str | None
    browser: str
    os: str
    device: str
    visitor_id: int


COLUMNS = tuple(field.name for field in fields(EventRow))
_COLUMN_LIST = ", ".join(COLUMNS)
_PLACEHOLDERS = ", ".join(f"${i}" for i in range(1, len(COLUMNS) + 1))
_CONFLICT = "ON CONFLICT (site_id, event_id, ts) DO NOTHING"
_SQL_TYPES = (
    "timestamptz", "uuid", "uuid", "text", "text", "text", "text",
    "text", "text", "text", "text", "text", "bigint",
)  # fmt: skip

Writer = Callable[[AsyncConnection, Sequence[EventRow]], Awaitable[int | None]]
"""Writes rows inside the caller's transaction; returns the inserted count if known."""


async def _driver(conn: AsyncConnection) -> AsyncpgConnection:
    raw = await conn.get_raw_connection()
    driver: AsyncpgConnection = raw.driver_connection  # type: ignore[assignment]
    return driver


def _inserted(status: str) -> int:
    """asyncpg returns the command tag, e.g. "INSERT 0 42"."""
    return int(status.rsplit(" ", 1)[1])


async def write_row_by_row(conn: AsyncConnection, rows: Sequence[EventRow]) -> int:
    """One INSERT per event: one network round trip per row."""
    driver = await _driver(conn)
    sql = f"INSERT INTO events ({_COLUMN_LIST}) VALUES ({_PLACEHOLDERS}) {_CONFLICT}"
    inserted = 0
    for row in rows:
        inserted += _inserted(await driver.execute(sql, *astuple(row)))
    return inserted


async def write_executemany(conn: AsyncConnection, rows: Sequence[EventRow]) -> None:
    """One prepared statement, executed per row in a pipeline (no per-row round trip
    wait). asyncpg's executemany does not return row counts, so duplicates are unknown."""
    driver = await _driver(conn)
    sql = f"INSERT INTO events ({_COLUMN_LIST}) VALUES ({_PLACEHOLDERS}) {_CONFLICT}"
    await driver.executemany(sql, [astuple(row) for row in rows])


async def write_unnest(conn: AsyncConnection, rows: Sequence[EventRow]) -> int:
    """One statement: each column is sent as an array and unnest() zips them into rows."""
    driver = await _driver(conn)
    arrays = ", ".join(f"${i}::{t}[]" for i, t in enumerate(_SQL_TYPES, start=1))
    sql = f"INSERT INTO events ({_COLUMN_LIST}) SELECT * FROM unnest({arrays}) {_CONFLICT}"
    columns = [list(column) for column in zip(*(astuple(row) for row in rows), strict=True)]
    return _inserted(await driver.execute(sql, *columns))


async def write_copy(conn: AsyncConnection, rows: Sequence[EventRow]) -> int:
    """COPY (the fastest bulk path in Postgres) into a per-connection temporary table,
    then INSERT … ON CONFLICT from it, because COPY itself cannot skip duplicates."""
    driver = await _driver(conn)
    await driver.execute(
        "CREATE TEMP TABLE IF NOT EXISTS events_staging "
        f"AS SELECT {_COLUMN_LIST} FROM events WITH NO DATA"
    )
    await driver.execute("TRUNCATE events_staging")
    await driver.copy_records_to_table(
        "events_staging", records=[astuple(row) for row in rows], columns=COLUMNS
    )
    return _inserted(
        await driver.execute(
            f"INSERT INTO events ({_COLUMN_LIST}) SELECT {_COLUMN_LIST} FROM events_staging "
            f"{_CONFLICT}"
        )
    )


WRITERS: dict[str, Writer] = {
    "row_by_row": write_row_by_row,
    "executemany": write_executemany,
    "unnest": write_unnest,
    "copy": write_copy,
}
