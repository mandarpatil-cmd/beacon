"""Test helpers shared by unit and integration tests."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon import sites
from beacon.app import create_app
from beacon.config import Settings
from beacon.keys import KeyKind

TIMESCALE_IMAGE = "timescale/timescaledb:2.32.1-pg17"
"""Must match compose.yaml (enforced by tests/unit/test_consistency.py)."""

UNREACHABLE_DATABASE_URL = "postgresql+asyncpg://beacon:beacon@127.0.0.1:1/beacon"
"""Port 1 refuses connections immediately: for tests that must not reach a database."""


def make_settings(database_url: str = UNREACHABLE_DATABASE_URL, **overrides: Any) -> Settings:
    """Build settings that ignore any developer `.env` file."""
    return Settings(_env_file=None, database_url=SecretStr(database_url), **overrides)


@asynccontextmanager
async def app_client(
    settings: Settings, app: FastAPI | None = None
) -> AsyncIterator[httpx.AsyncClient]:
    """Run the app's lifespan and yield an in-process HTTP client for it."""
    app = app or create_app(settings)
    async with app.router.lifespan_context(app):
        # Like a real server: an unhandled error becomes a 500 response, not a test crash.
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://beacon.test") as client:
            yield client


@dataclass(frozen=True)
class TestSite:
    __test__ = False  # not a pytest test class

    id: uuid.UUID
    domain: str
    origin: str
    write_key: str
    read_key: str


async def create_test_site(engine: AsyncEngine, origins: list[str] | None = None) -> TestSite:
    """A new site with one write and one read key. Unique per call, so tests stay isolated."""
    domain = f"t{uuid.uuid4().hex[:12]}.example"
    async with engine.begin() as conn:
        site = await sites.create_site(conn, "Test site", domain, origins)
        write = await sites.create_api_key(conn, site.id, KeyKind.WRITE)
        read = await sites.create_api_key(conn, site.id, KeyKind.READ)
    return TestSite(site.id, domain, site.allowed_origins[0], write.plaintext, read.plaintext)
