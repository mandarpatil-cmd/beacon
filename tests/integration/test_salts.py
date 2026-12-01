import asyncio
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon.privacy import SaltStore
from beacon.schema import visitor_salts

WINDOW = timedelta(hours=72)


async def test_concurrent_replicas_agree_on_one_salt_per_day(engine: AsyncEngine) -> None:
    day = date(2031, 1, 15)
    clock = lambda: datetime(2031, 1, 15, 12, tzinfo=UTC)  # noqa: E731
    replicas = [SaltStore(engine, WINDOW, clock) for _ in range(8)]

    salts = await asyncio.gather(*(replica.salt_for(day) for replica in replicas))

    assert len(set(salts)) == 1
    assert len(salts[0]) == 32


async def test_a_cached_salt_needs_no_database_round_trip(engine: AsyncEngine) -> None:
    store = SaltStore(engine, WINDOW, lambda: datetime(2031, 2, 1, tzinfo=UTC))
    first = await store.salt_for(date(2031, 2, 1))
    store._engine = None  # type: ignore[assignment]  # any database access would now fail
    assert await store.salt_for(date(2031, 2, 1)) == first


async def test_salts_that_can_no_longer_be_used_are_deleted(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            insert(visitor_salts),
            [{"day": date(2032, 3, d), "salt": bytes([d]) * 32} for d in (1, 2, 3, 4)],
        )
    # 2032-03-07 12:00 minus 72 h = 03-04 12:00: days before 03-04 are deleted.
    store = SaltStore(engine, WINDOW, lambda: datetime(2032, 3, 7, 12, tzinfo=UTC))
    await store.salt_for(date(2032, 3, 7))

    async with engine.connect() as conn:
        days = set((await conn.execute(select(visitor_salts.c.day))).scalars())
    assert {date(2032, 3, 1), date(2032, 3, 2), date(2032, 3, 3)}.isdisjoint(days)
    assert {date(2032, 3, 4), date(2032, 3, 7)} <= days
