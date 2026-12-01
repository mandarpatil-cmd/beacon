import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from typer.testing import CliRunner

from beacon.auth import KeyAuthenticator
from beacon.cli import app
from beacon.demo import DAYS, seed_demo
from beacon.keys import KeyKind
from beacon.schema import events, stats_daily
from tests.conftest import migrate


@pytest.fixture
async def demo_engine(fresh_database_url: str) -> AsyncIterator[AsyncEngine]:
    await migrate(fresh_database_url)
    engine = create_async_engine(fresh_database_url)
    yield engine
    await engine.dispose()


async def test_seeds_a_month_of_traffic_once_and_prints_working_keys(
    demo_engine: AsyncEngine,
) -> None:
    now = datetime.now(UTC)
    first = await seed_demo(demo_engine, origin="http://localhost:8080", now=now)
    second = await seed_demo(demo_engine, origin="http://localhost:8080", now=now)

    assert first.events_seeded > 10_000
    assert second.events_seeded == 0  # idempotent: history is only seeded once
    assert second.site_id == first.site_id

    async with demo_engine.connect() as conn:
        oldest, names, multi_page_visitors = (
            await conn.execute(
                select(
                    func.min(events.c.ts),
                    func.array_agg(events.c.name.distinct()),
                    func.count(events.c.visitor_id.distinct()),
                ).where(events.c.site_id == first.site_id)
            )
        ).one()
        materialised = await conn.scalar(
            select(func.sum(stats_daily.c.events)).where(stats_daily.c.site_id == first.site_id)
        )
    assert oldest < now - timedelta(days=DAYS - 1)
    assert set(names) == {"pageview", "signup"}
    assert multi_page_visitors < first.events_seeded  # visitors view several pages
    assert materialised == first.events_seeded

    auth = KeyAuthenticator(demo_engine)
    read = await auth.authenticate(second.read_key, KeyKind.READ)
    write = await auth.authenticate(second.write_key, KeyKind.WRITE)
    assert read is not None and read.site_id == first.site_id
    assert write is not None and write.allowed_origins == ("http://localhost:8080",)


def test_the_cli_prints_dashboard_and_demo_links(
    fresh_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    asyncio.run(migrate(fresh_database_url))
    monkeypatch.setenv("BEACON_DATABASE_URL", fresh_database_url)

    result = CliRunner().invoke(app, ["demo-seed", "--public-url", "http://localhost:8080/"])

    assert result.exit_code == 0, result.output
    assert re.search(
        r"Dashboard: http://localhost:8080/#site=[0-9a-f-]{36}&key=bcn_r_", result.output
    )
    assert re.search(
        r"Demo site: http://localhost:8080/demo/#key=bcn_w_\S+&api=http://localhost:8080$",
        result.output,
        re.MULTILINE,
    )
