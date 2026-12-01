from tests.helpers import app_client, make_settings


async def test_readyz_is_200_against_a_real_database(database_url: str) -> None:
    async with app_client(make_settings(database_url)) as client:
        response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
