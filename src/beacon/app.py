"""Application factory.

Run with `uvicorn beacon.app:create_app --factory`. A factory (instead of a module-level
`app`) lets tests build an app with their own settings, and means importing the
package never reads the environment or opens connections.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from beacon import __version__
from beacon.api import health
from beacon.auth import KeyAuthenticator
from beacon.config import Settings
from beacon.db import Database
from beacon.logs import configure_logging
from beacon.ttlcache import TTLCache

log = structlog.get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()  # values come from BEACON_* environment variables
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database.from_settings(settings)
        app.state.db = db
        app.state.authenticator = KeyAuthenticator(
            db.write,
            TTLCache(settings.api_key_cache_ttl.total_seconds(), max_entries=10_000),
        )
        log.info("startup", version=__version__)
        try:
            yield
        finally:
            await db.dispose()
            log.info("shutdown")

    app = FastAPI(
        title="Beacon",
        version=__version__,
        summary="Self-hosted, cookieless web analytics API.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.include_router(health.router)
    return app
