"""Test helpers shared by unit and integration tests."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from pydantic import SecretStr

from beacon.app import create_app
from beacon.config import Settings

TIMESCALE_IMAGE = "timescale/timescaledb:2.32.1-pg17"
"""Must match compose.yaml (enforced by tests/unit/test_consistency.py)."""

UNREACHABLE_DATABASE_URL = "postgresql+asyncpg://beacon:beacon@127.0.0.1:1/beacon"
"""Port 1 refuses connections immediately: for tests that must not reach a database."""


def make_settings(database_url: str = UNREACHABLE_DATABASE_URL, **overrides: Any) -> Settings:
    """Build settings that ignore any developer `.env` file."""
    return Settings(_env_file=None, database_url=SecretStr(database_url), **overrides)


@asynccontextmanager
async def app_client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """Run the app's lifespan and yield an in-process HTTP client for it."""
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://beacon.test") as client:
            yield client
