"""Liveness and readiness probes.

* `/livez`  answers "is the process alive?" and never touches the database, so a slow
  database does not get healthy containers restarted.
* `/readyz` answers "should this replica receive traffic?" and runs every readiness check.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import text

from beacon.api.deps import get_db
from beacon.db import Database

READINESS_TIMEOUT_SECONDS = 1.0

ReadinessCheck = Callable[[Database], Awaitable[None]]
"""Raises if the check fails; the exception message is reported (it must not hold secrets)."""


async def check_database(db: Database) -> None:
    async with db.read.connect() as conn:
        await conn.execute(text("SELECT 1"))


READINESS_CHECKS: dict[str, ReadinessCheck] = {
    "database": check_database,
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


@router.get("/readyz", responses={503: {"model": ReadinessReport}})
async def readyz(response: Response, db: Annotated[Database, Depends(get_db)]) -> ReadinessReport:
    results: dict[str, str] = {}
    for name, check in READINESS_CHECKS.items():
        try:
            async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
                await check(db)
        except TimeoutError:
            results[name] = "timed out"
        except Exception as exc:
            results[name] = f"failed: {type(exc).__name__}"
        else:
            results[name] = "ok"

    ready = all(result == "ok" for result in results.values())
    response.status_code = 200 if ready else 503
    return ReadinessReport(status="ready" if ready else "unavailable", checks=results)
