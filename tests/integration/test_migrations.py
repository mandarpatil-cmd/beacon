import asyncio
import io

from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from beacon.migrate import alembic_config, head_revision
from tests.conftest import migrate


async def _scalar(url: str, sql: str) -> object:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(text(sql))
    finally:
        await engine.dispose()


async def test_upgrade_downgrade_upgrade_round_trip(fresh_database_url: str) -> None:
    url = fresh_database_url

    await migrate(url)
    assert await _scalar(url, "SELECT version_num FROM alembic_version") == head_revision()

    await asyncio.to_thread(command.downgrade, alembic_config(url), "base")
    assert await _scalar(url, "SELECT to_regclass('public.events')") is None
    assert await _scalar(url, "SELECT to_regclass('public.sites')") is None
    # TimescaleDB's own background jobs (telemetry, job-history retention) have no table.
    table_jobs = (
        "SELECT count(*) FROM timescaledb_information.jobs WHERE hypertable_name IS NOT NULL"
    )
    assert await _scalar(url, table_jobs) == 0

    await migrate(url)
    assert (
        await _scalar(url, "SELECT count(*) FROM timescaledb_information.continuous_aggregates")
        == 8
    )


def test_offline_mode_renders_the_sql_without_a_database() -> None:
    config = alembic_config("postgresql+asyncpg://unused@localhost/unused")
    buffer = io.StringIO()
    config.output_buffer = buffer
    command.upgrade(config, "head", sql=True)
    sql = buffer.getvalue()
    assert "create_hypertable('events'" in sql
    assert "timescaledb.materialized_only = false" in sql
