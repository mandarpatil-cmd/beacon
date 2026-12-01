"""The schema that the migrations promise, read back from TimescaleDB's own catalog."""

from datetime import timedelta
from typing import Any

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon.api.health import read_storage_policies
from beacon.invariants import MIGRATION_POLICIES
from beacon.schema import BREAKDOWN_DIMENSIONS, metadata

AGGREGATES = {"stats_hourly", "stats_daily", *(f"stats_daily_{d}" for d in BREAKDOWN_DIMENSIONS)}


async def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async with engine.connect() as conn:
        return list((await conn.execute(text(sql))).all())


async def test_events_is_a_hypertable_with_one_day_chunks_on_ts(engine: AsyncEngine) -> None:
    rows = await _rows(
        engine,
        "SELECT column_name, time_interval FROM timescaledb_information.dimensions "
        "WHERE hypertable_name = 'events'",
    )
    assert rows == [("ts", timedelta(days=1))]


async def test_events_has_exactly_the_two_intended_indexes(engine: AsyncEngine) -> None:
    rows = await _rows(engine, "SELECT indexname FROM pg_indexes WHERE tablename = 'events'")
    assert {name for (name,) in rows} == {"uq_events_site_id_event_id_ts", "ix_events_site_id_ts"}


async def test_columnstore_segments_by_site_and_orders_by_time(engine: AsyncEngine) -> None:
    rows = await _rows(
        engine,
        "SELECT segmentby, orderby FROM timescaledb_information.hypertable_columnstore_settings "
        "WHERE hypertable = 'events'::regclass",
    )
    assert rows == [("site_id", "ts DESC")]


async def test_raw_event_policies(engine: AsyncEngine) -> None:
    rows = await _rows(
        engine,
        "SELECT proc_name, config->>'compress_after', config->>'drop_after' "
        "FROM timescaledb_information.jobs WHERE hypertable_name = 'events' ORDER BY proc_name",
    )
    assert rows == [
        ("policy_compression", "7 days", None),
        ("policy_retention", None, "90 days"),
    ]


async def test_every_aggregate_is_real_time_refreshed_and_retained(engine: AsyncEngine) -> None:
    views = await _rows(
        engine,
        "SELECT view_name, materialized_only FROM timescaledb_information.continuous_aggregates",
    )
    assert {name for name, _ in views} == AGGREGATES
    assert all(materialized_only is False for _, materialized_only in views)

    jobs = await _rows(
        engine,
        "SELECT hypertable_name, proc_name, config FROM timescaledb_information.jobs "
        "WHERE hypertable_name LIKE 'stats_%'",
    )
    for view in AGGREGATES:
        configs = {proc: config for name, proc, config in jobs if name == view}
        refresh = configs["policy_refresh_continuous_aggregate"]
        assert (refresh["start_offset"], refresh["end_offset"]) == ("4 days", "01:00:00")
        assert configs["policy_retention"]["drop_after"] == "730 days"


async def test_policies_match_the_values_the_settings_validate_against(
    engine: AsyncEngine,
) -> None:
    """Catches drift between invariants.MIGRATION_POLICIES and the migrations."""
    async with engine.connect() as conn:
        assert await read_storage_policies(conn) == MIGRATION_POLICIES


async def test_core_table_definitions_match_the_migrations(engine: AsyncEngine) -> None:
    def diff(conn: Connection) -> list[Any]:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        return list(compare_metadata(context, metadata))

    async with engine.connect() as conn:
        assert await conn.run_sync(diff) == []
