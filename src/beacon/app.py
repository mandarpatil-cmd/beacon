"""Application factory.

Run with `uvicorn beacon.app:create_app --factory`. A factory (instead of a module-level
`app`) lets tests build an app with their own settings, and means importing the
package never reads the environment or opens connections.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel, Field

from beacon import __version__
from beacon.api import health, ingest, ops, stats
from beacon.api.cors import SplitCORSMiddleware
from beacon.api.errors import register_error_handlers
from beacon.api.middleware import RequestContextMiddleware
from beacon.auth import KeyAuthenticator
from beacon.config import Settings
from beacon.db import Database
from beacon.ingest.models import MAX_BATCH, RawEvent
from beacon.ingest.service import IngestService
from beacon.ingest.writers import WRITERS
from beacon.logs import configure_logging
from beacon.privacy import SaltStore
from beacon.ttlcache import TTLCache

log = structlog.get_logger(__name__)


class IngestRequest(BaseModel):
    """Documentation-only model: the endpoint parses its body by hand (size limit,
    text/plain support, per-event validation), so FastAPI cannot infer this schema."""

    key: str | None = Field(default=None, description="Write key (or use ?key=).")
    events: list[RawEvent] = Field(min_length=1, max_length=MAX_BATCH)


def _extra_schemas() -> dict[str, Any]:
    schema = IngestRequest.model_json_schema(ref_template="#/components/schemas/{model}")
    definitions: dict[str, Any] = schema.pop("$defs", {})
    return {"IngestRequest": schema, **definitions}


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
        app.state.ingest = IngestService(
            engine=db.write,
            salts=SaltStore(db.write, settings.ingest_window),
            writer=WRITERS[settings.write_strategy],
            ingest_window=settings.ingest_window,
            future_tolerance=settings.future_tolerance,
        )
        log.info("startup", version=__version__, write_strategy=settings.write_strategy)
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
    # Added last = outermost: every response, CORS preflights included, gets a request ID.
    app.add_middleware(SplitCORSMiddleware, read_origins=settings.read_cors_origins)
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(ops.router)
    app.include_router(ingest.router)
    app.include_router(stats.router)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(
                title=app.title, version=app.version, summary=app.summary, routes=app.routes
            )
            schema.setdefault("components", {}).setdefault("schemas", {}).update(_extra_schemas())
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app
