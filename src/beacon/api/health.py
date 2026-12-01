"""Liveness and readiness probes.

* `/livez`  answers "is the process alive?" and never touches the database, so a slow
  database does not get healthy containers restarted.
* `/readyz` answers "should this replica receive traffic?": the database answers within
  one second, the schema is at the latest migration, and the storage policies that are
  actually configured in TimescaleDB satisfy the time-window invariants.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from beacon.api.deps import get_db, get_settings
from beacon.config import Settings
from beacon.db import Database
from beacon.invariants import StoragePolicies, invariant_violations
from beacon.migrate import head_revision

READINESS_TIMEOUT_SECONDS = 1.0


class CheckFailedError(Exception):
    """A readiness check failed; the message is safe to show to callers."""


async def check_migrations(conn: AsyncConnection, settings: Settings) -> None:
    current = await conn.scalar(text("SELECT version_num FROM alembic_version"))
    if current != head_revision():
        raise CheckFailedError(f"schema at {current}, expected {head_revision()}")


async def read_storage_policies(conn: AsyncConnection) -> StoragePolicies | None:
    """Read the configured policies back from TimescaleDB (None if any is missing)."""
    row = (
        await conn.execute(
            text(
                """
                SELECT
                  (SELECT min((config->>'start_offset')::interval)
                     FROM timescaledb_information.jobs
                    WHERE proc_name = 'policy_refresh_continuous_aggregate'),
                  (SELECT (config->>'compress_after')::interval
                     FROM timescaledb_information.jobs
                    WHERE proc_name = 'policy_compression' AND hypertable_name = 'events'),
                  (SELECT (config->>'drop_after')::interval
                     FROM timescaledb_information.jobs
                    WHERE proc_name = 'policy_retention' AND hypertable_name = 'events')
                """
            )
        )
    ).one()
    if any(value is None for value in row):
        return None
    return StoragePolicies(refresh_window=row[0], compress_after=row[1], raw_retention=row[2])


async def check_storage_invariants(conn: AsyncConnection, settings: Settings) -> None:
    policies = await read_storage_policies(conn)
    if policies is None:
        raise CheckFailedError("a refresh, columnstore or retention policy is missing")
    violations = invariant_violations(settings.ingest_window, policies)
    if violations:
        raise CheckFailedError("; ".join(violations))


ReadinessCheck = Callable[[AsyncConnection, Settings], Awaitable[None]]

READINESS_CHECKS: dict[str, ReadinessCheck] = {
    "migrations": check_migrations,
    "storage_invariants": check_storage_invariants,
}

router = APIRouter(tags=["health"])


class LivenessReport(BaseModel):
    status: Literal["ok"] = "ok"


class ReadinessReport(BaseModel):
    status: Literal["ready", "unavailable"]
    checks: dict[str, str]


@router.get("/livez")
async def livez() -> LivenessReport:
    return LivenessReport()


async def _run_checks(db: Database, settings: Settings) -> dict[str, str]:
    results: dict[str, str] = {}
    async with db.read.connect() as conn:
        await conn.execute(text("SELECT 1"))
        results["database"] = "ok"
        for name, check in READINESS_CHECKS.items():
            try:
                await check(conn, settings)
            except CheckFailedError as exc:
                results[name] = f"failed: {exc}"
            except Exception as exc:
                # e.g. alembic_version missing on an unmigrated database. Report the type
                # only: driver messages can contain connection details.
                results[name] = f"failed: {type(exc).__name__}"
                await conn.rollback()
            else:
                results[name] = "ok"
    return results


@router.get("/readyz", responses={503: {"model": ReadinessReport}})
async def readyz(
    response: Response,
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadinessReport:
    try:
        async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
            results = await _run_checks(db, settings)
    except TimeoutError:
        results = {"database": "timed out"}
    except Exception as exc:
        results = {"database": f"failed: {type(exc).__name__}"}

    ready = len(results) == len(READINESS_CHECKS) + 1 and all(
        result == "ok" for result in results.values()
    )
    response.status_code = 200 if ready else 503
    return ReadinessReport(status="ready" if ready else "unavailable", checks=results)
