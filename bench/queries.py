"""Query latency and storage at scale: raw hypertable vs continuous aggregates.

    docker compose --profile bench run --rm bench python -m bench.queries

1. Creates a separate database (`beacon_bench`) and migrates it, so the dev data is untouched.
2. Pauses TimescaleDB's background jobs, so nothing compresses or refreshes mid-measurement.
3. Seeds BENCH_ROWS events (default 10M) over 90 days across 50 sites with SQL
   generate_series. Traffic is skewed: site k gets a share ∝ a power law (site 0 ≈ 27%),
   and path popularity is skewed too.
4. Refreshes every continuous aggregate, then records storage before compression,
   compresses chunks older than 7 days (what the policy would do), records storage again.
5. For the busiest site: a 30-day daily timeseries and a top-10-paths query, each on raw
   events and on the aggregates, with identical semantics. Median and p95 of 20 warm runs,
   checks raw and aggregate answers are equal, and saves EXPLAIN (ANALYZE, BUFFERS).
6. Drops the database (set BENCH_KEEP=1 to keep it).
"""

import asyncio
import json
import os
import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from beacon.config import Settings
from beacon.migrate import alembic_config
from bench.environment import collect
from bench.write_strategies import percentile

ROWS = int(os.environ.get("BENCH_ROWS", "10000000"))
SITES = 50
DAYS = 90
SEED_CHUNK = 1_000_000
SKEW = 3.0  # site index = floor(SITES * random()^SKEW): a power-law share per site
WARMUP_RUNS, MEASURED_RUNS = 3, 20
DATABASE = "beacon_bench"
RESULTS = Path(__file__).parent / "results"
AGGREGATES = [
    "stats_hourly", "stats_daily", "stats_daily_path", "stats_daily_referrer_host",
    "stats_daily_utm_source", "stats_daily_browser", "stats_daily_os", "stats_daily_device",
]  # fmt: skip

SEED_SQL = """
INSERT INTO events (ts, received_at, site_id, event_id, name, path, referrer_host,
                    utm_source, browser, os, device, visitor_id)
SELECT g.ts, g.ts, (CAST(:sites AS uuid[]))[g.site + 1], gen_random_uuid(),
       CASE WHEN g.r_name < 0.95 THEN 'pageview' WHEN g.r_name < 0.98 THEN 'signup'
            ELSE 'outbound_click' END,
       '/page/' || floor(200 * power(g.r_path, 2.5))::int,
       (ARRAY[NULL, NULL, NULL, 'google.com', 'news.ycombinator.com', 'github.com',
              'twitter.com', 'reddit.com'])[1 + floor(random() * 8)::int],
       CASE WHEN random() < 0.1
            THEN (ARRAY['newsletter', 'twitter', 'hn'])[1 + floor(random() * 3)::int] END,
       (ARRAY['Chrome', 'Safari', 'Firefox', 'Edge', 'Chrome Mobile', 'Mobile Safari'])
           [1 + floor(random() * 6)::int],
       (ARRAY['Windows', 'Mac OS X', 'iOS', 'Android', 'Linux'])[1 + floor(random() * 5)::int],
       (ARRAY['desktop', 'desktop', 'mobile', 'mobile', 'tablet'])[1 + floor(random() * 5)::int],
       -- about three pageviews per visitor per day: the id pool scales with the site's share
       floor(random() * (CAST(:pools AS int[]))[g.site + 1])::bigint
FROM (
    SELECT now() - random() * INTERVAL '90 days' AS ts,
           least(floor(:n_sites * power(random(), :skew))::int, :n_sites - 1) AS site,
           random() AS r_name, random() AS r_path
    FROM generate_series(1, :rows)
) AS g
"""

QUERIES = {
    "timeseries_30d_raw": """
        SELECT time_bucket('1 day', ts) AS day, count(*) AS pageviews
        FROM events
        WHERE site_id = :site AND name = 'pageview' AND ts >= :start AND ts < :end
        GROUP BY day ORDER BY day""",
    "timeseries_30d_aggregate": """
        SELECT bucket AS day, sum(events) AS pageviews
        FROM stats_daily
        WHERE site_id = :site AND name = 'pageview' AND bucket >= :start AND bucket < :end
        GROUP BY bucket ORDER BY bucket""",
    # Same semantics as the aggregate: visitors = sum of daily distinct visitors.
    "top_paths_30d_raw": """
        SELECT path, sum(pageviews) AS pageviews, sum(visitors) AS visitors
        FROM (SELECT path, time_bucket('1 day', ts) AS day, count(*) AS pageviews,
                     count(DISTINCT visitor_id) AS visitors
              FROM events
              WHERE site_id = :site AND name = 'pageview' AND ts >= :start AND ts < :end
              GROUP BY path, day) AS daily
        GROUP BY path ORDER BY pageviews DESC, path LIMIT 10""",
    "top_paths_30d_aggregate": """
        SELECT value AS path, sum(pageviews) AS pageviews, sum(visitors) AS visitors
        FROM stats_daily_path
        WHERE site_id = :site AND day >= :start AND day < :end
        GROUP BY value ORDER BY pageviews DESC, path LIMIT 10""",
}


def _site_pools(total_rows: int) -> list[int]:
    shares = [((k + 1) / SITES) ** (1 / SKEW) - (k / SITES) ** (1 / SKEW) for k in range(SITES)]
    return [max(10, round(total_rows * share / DAYS / 3)) for share in shares]


async def _fresh_database(admin_url: str) -> str:
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
        await conn.execute(text(f"CREATE DATABASE {DATABASE}"))
    await admin.dispose()
    url = make_url(admin_url).set(database=DATABASE).render_as_string(hide_password=False)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    return url


async def _sizes(conn: AsyncConnection) -> dict[str, int]:
    row = (
        await conn.execute(
            text(
                "SELECT table_bytes, index_bytes, toast_bytes, total_bytes "
                "FROM hypertable_detailed_size('events')"
            )
        )
    ).one()
    return dict(row._mapping)


async def _timed(
    conn: AsyncConnection, sql: str, params: dict[str, Any]
) -> tuple[float, list[Any]]:
    start = time.perf_counter()
    rows = list((await conn.execute(text(sql), params)).all())
    return time.perf_counter() - start, rows


async def main() -> None:
    admin_url = Settings().database_url.get_secret_value()
    url = await _fresh_database(admin_url)
    engine: AsyncEngine = create_async_engine(
        url, connect_args={"server_settings": {"timezone": "UTC"}}
    )
    autocommit = engine.execution_options(isolation_level="AUTOCOMMIT")
    site_ids = [uuid.uuid4() for _ in range(SITES)]
    timings: dict[str, float] = {}

    async with autocommit.connect() as conn:
        environment = await collect(conn)
        # Nothing may compress, refresh or drop chunks while we measure.
        await conn.execute(
            text(
                "SELECT alter_job(job_id, scheduled => false) FROM timescaledb_information.jobs "
                "WHERE hypertable_name IS NOT NULL"
            )
        )

        started = time.perf_counter()
        for offset in range(0, ROWS, SEED_CHUNK):
            await conn.execute(
                text(SEED_SQL),
                {
                    "sites": [str(s) for s in site_ids],
                    "pools": _site_pools(ROWS),
                    "n_sites": SITES,
                    "skew": SKEW,
                    "rows": min(SEED_CHUNK, ROWS - offset),
                },
            )
            print(f"seeded {min(offset + SEED_CHUNK, ROWS):,} / {ROWS:,} rows", flush=True)
        timings["seed_s"] = time.perf_counter() - started
        await conn.execute(text("ANALYZE events"))

        started = time.perf_counter()
        for view in AGGREGATES:
            await conn.execute(text(f"CALL refresh_continuous_aggregate('{view}', NULL, NULL)"))
        timings["refresh_all_aggregates_s"] = time.perf_counter() - started
        print("aggregates refreshed", flush=True)

        before = await _sizes(conn)
        started = time.perf_counter()
        compressed = await conn.scalar(
            text(
                "SELECT count(compress_chunk(c, if_not_compressed => true)) "
                "FROM show_chunks('events', older_than => INTERVAL '7 days') AS c"
            )
        )
        timings["compress_s"] = time.perf_counter() - started
        after = await _sizes(conn)
        await conn.execute(text("ANALYZE events"))
        chunks = await conn.scalar(text("SELECT count(*) FROM show_chunks('events')"))
        site_rows = (
            await conn.execute(
                text("SELECT site_id, count(*) FROM events GROUP BY site_id ORDER BY 2 DESC")
            )
        ).all()
        print("compressed", flush=True)

        busiest = site_rows[0][0]
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        params = {
            "site": busiest,
            "start": today - timedelta(days=29),
            "end": today + timedelta(days=1),
        }
        queries: dict[str, Any] = {}
        answers: dict[str, list[Any]] = {}
        explain_dir = RESULTS / "explain"
        explain_dir.mkdir(parents=True, exist_ok=True)
        for name, sql in QUERIES.items():
            for _ in range(WARMUP_RUNS):
                await _timed(conn, sql, params)
            samples = []
            for _ in range(MEASURED_RUNS):
                elapsed, rows = await _timed(conn, sql, params)
                samples.append(elapsed)
            answers[name] = [tuple(row) for row in rows]
            plan = await conn.execute(text(f"EXPLAIN (ANALYZE, BUFFERS) {sql}"), params)
            (explain_dir / f"{name}.txt").write_text(
                "\n".join(line for (line,) in plan) + "\n", encoding="utf-8", newline="\n"
            )
            queries[name] = {
                "median_ms": round(statistics.median(samples) * 1000, 2),
                "p95_ms": round(percentile(samples, 0.95) * 1000, 2),
                "rows_returned": len(rows),
                "explain": f"bench/results/explain/{name}.txt",
            }
            print(f"{name}: {queries[name]['median_ms']} ms", flush=True)

        # Re-enable the jobs in case the database is kept for inspection.
        await conn.execute(
            text(
                "SELECT alter_job(job_id, scheduled => true) FROM timescaledb_information.jobs "
                "WHERE hypertable_name IS NOT NULL"
            )
        )
    await engine.dispose()

    if os.environ.get("BENCH_KEEP") != "1":
        admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text(f"DROP DATABASE {DATABASE} WITH (FORCE)"))
        await admin.dispose()

    result = {
        "benchmark": "queries",
        "environment": environment,
        "dataset": {
            "rows": ROWS,
            "sites": SITES,
            "days": DAYS,
            "chunks": chunks,
            "busiest_site_rows": site_rows[0][1],
            "busiest_site_share": round(site_rows[0][1] / ROWS, 3),
            "skew": f"site index = floor({SITES} * random()^{SKEW})",
        },
        "timings_s": {key: round(value, 1) for key, value in timings.items()},
        "storage": {
            "chunks_compressed": compressed,
            "before_compression": before,
            "after_compression": after,
            "total_ratio": round(before["total_bytes"] / after["total_bytes"], 2),
        },
        "queries": {
            "window": "the busiest site, last 30 UTC days (23 compressed + 7 uncompressed)",
            "warmup_runs": WARMUP_RUNS,
            "measured_runs": MEASURED_RUNS,
            "results": queries,
            "raw_and_aggregate_answers_match": {
                "timeseries_30d": answers["timeseries_30d_raw"]
                == answers["timeseries_30d_aggregate"],
                "top_paths_30d": answers["top_paths_30d_raw"] == answers["top_paths_30d_aggregate"],
            },
        },
    }
    (RESULTS / "queries.json").write_text(
        json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {RESULTS / 'queries.json'}")


if __name__ == "__main__":
    asyncio.run(main())
