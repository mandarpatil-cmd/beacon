from tests.helpers import app_client, make_settings


async def test_livez_does_not_need_the_database() -> None:
    async with app_client(make_settings()) as client:
        response = await client.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readyz_is_503_when_the_database_is_unreachable() -> None:
    async with app_client(make_settings()) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["database"].startswith(("failed", "timed out"))
