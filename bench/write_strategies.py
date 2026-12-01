"""Benchmark: the four write strategies x batch sizes, at the database level.

Each batch is written in its own transaction, exactly as the API does. Per batch we time
the whole transaction (begin → write → commit). Every cell is measured in several
repetitions with the cell order shuffled, so slow drift (autovacuum, chunk creation,
caches warming up) does not systematically favour one strategy.

Run:  docker compose --profile bench run --rm bench python -m bench.write_strategies
"""

import asyncio
import json
import random
import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from beacon.config import Settings
from beacon.ingest.writers import WRITERS, EventRow
from beacon.schema import events
from bench.environment import collect

BATCH_SIZES = (1, 10, 100, 500, 1000)
EVENTS_PER_CELL = 10_000
MIN_BATCHES_PER_CELL = 30
REPETITIONS = 3
WARMUP_BATCHES = 3
RESULTS = Path(__file__).parent / "results" / "write_strategies.json"

PATHS = ["/", "/pricing", "/blog", "/docs", "/about", "/blog/launch", "/signup"]
REFERRERS = [None, None, "google.com", "news.ycombinator.com", "twitter.com"]


def make_rows(site_id: uuid.UUID, count: int) -> list[EventRow]:
    now = datetime.now(UTC)
    return [
        EventRow(
            ts=now - timedelta(seconds=random.uniform(0, 3600)),  # noqa: S311 - test data
            site_id=site_id,
            event_id=uuid.uuid4(),
            name="pageview",
            path=random.choice(PATHS),  # noqa: S311
            referrer_host=random.choice(REFERRERS),  # noqa: S311
            utm_source=None,
            utm_medium=None,
            utm_campaign=None,
            browser="Chrome",
            os="Windows",
            device="desktop",
            visitor_id=random.getrandbits(63),
        )
        for _ in range(count)
    ]


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


async def time_batches(
    engine: AsyncEngine, strategy: str, size: int, batches: int, site_id: uuid.UUID
) -> list[float]:
    writer = WRITERS[strategy]
    latencies = []
    for _ in range(batches):
        rows = make_rows(site_id, size)
        start = time.perf_counter()
        async with engine.begin() as conn:
            await writer(conn, rows)
        latencies.append(time.perf_counter() - start)
    return latencies


async def main() -> None:
    settings = Settings()
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=1,
        max_overflow=0,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )
    site_id = uuid.uuid4()  # benchmark rows are tagged and deleted afterwards
    cells = [(strategy, size) for strategy in WRITERS for size in BATCH_SIZES]
    latencies: dict[tuple[str, int], list[float]] = {cell: [] for cell in cells}

    try:
        async with engine.connect() as conn:
            environment = await collect(conn)
        for strategy, size in cells:  # warm-up: prepared statements, temp table, caches
            await time_batches(engine, strategy, size, WARMUP_BATCHES, site_id)

        for repetition in range(REPETITIONS):
            random.shuffle(cells)
            for strategy, size in cells:
                batches = max(MIN_BATCHES_PER_CELL, EVENTS_PER_CELL // size) // REPETITIONS
                latencies[(strategy, size)] += await time_batches(
                    engine, strategy, size, batches, site_id
                )
                print(f"rep {repetition + 1}/{REPETITIONS} {strategy:<12} size {size:>4} done")
    finally:
        async with engine.begin() as conn:
            await conn.execute(delete(events).where(events.c.site_id == site_id))
        await engine.dispose()

    results: list[dict[str, Any]] = []
    for (strategy, size), samples in sorted(latencies.items()):
        median, p95 = statistics.median(samples), percentile(samples, 0.95)
        results.append(
            {
                "strategy": strategy,
                "batch_size": size,
                "batches": len(samples),
                "median_ms": round(median * 1000, 3),
                "p95_ms": round(p95 * 1000, 3),
                "events_per_s_at_median": round(size / median),
                "events_per_s_at_p95": round(size / p95),
            }
        )
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(
        json.dumps(
            {
                "benchmark": "write_strategies",
                "environment": environment,
                "parameters": {
                    "batch_sizes": BATCH_SIZES,
                    "events_per_cell": EVENTS_PER_CELL,
                    "min_batches_per_cell": MIN_BATCHES_PER_CELL,
                    "repetitions": REPETITIONS,
                    "warmup_batches": WARMUP_BATCHES,
                    "transaction_per_batch": True,
                    "connections": 1,
                },
                "results": results,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",  # LF on every OS (.gitattributes)
    )
    print(f"wrote {RESULTS}")


if __name__ == "__main__":
    asyncio.run(main())
