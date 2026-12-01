from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import migrate
from tests.helpers import app_client, make_settings


async def test_readyz_is_200_on_a_migrated_database(migrated_url: str) -> None:
    async with app_client(make_settings(migrated_url)) as client:
        response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "migrations": "ok", "storage_invariants": "ok"},
    }


async def test_readyz_is_503_before_migrations_have_run(fresh_database_url: str) -> None:
    async with app_client(make_settings(fresh_database_url)) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    checks = response.json()["checks"]
    assert checks["database"] == "ok"
    assert checks["migrations"].startswith("failed")
    assert checks["storage_invariants"].startswith("failed")


async def test_readyz_is_503_when_a_live_policy_breaks_the_invariants(
    fresh_database_url: str,
) -> None:
    await migrate(fresh_database_url)
    engine = create_async_engine(fresh_database_url)
    async with engine.begin() as conn:
        # Someone "optimises" storage by compressing after 2 days: late events (up to 72 h)
        # would land in compressed chunks.
        await conn.execute(text("CALL remove_columnstore_policy('events')"))
        await conn.execute(
            text("CALL add_columnstore_policy('events', after => INTERVAL '2 days')")
        )
    await engine.dispose()

    async with app_client(make_settings(fresh_database_url)) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert "compress after (2 days, 0:00:00)" in response.json()["checks"]["storage_invariants"]
