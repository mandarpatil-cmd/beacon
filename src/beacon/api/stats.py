"""The read API: aggregated stats, realtime visitors and the raw event export.

Every endpoint needs a read key for the site in the path (`Authorization: Bearer bcn_r_…`).
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncConnection

from beacon.api.deps import ReadAccess, get_db
from beacon.db import Database
from beacon.stats import queries
from beacon.stats.cursor import decode_cursor, encode_cursor
from beacon.stats.models import (
    Breakdown,
    BreakdownRow,
    Dimension,
    EventPage,
    ExportedEvent,
    Point,
    Range,
    Realtime,
    Summary,
    Timeseries,
)
from beacon.stats.ranges import Interval, RangeError, snap

router = APIRouter(prefix="/v1/sites/{site_id}", tags=["stats"])

From = Annotated[
    AwareDatetime,
    Query(alias="from", description="ISO 8601 with a timezone, e.g. 2026-11-01T00:00:00Z."),
]
To = Annotated[AwareDatetime, Query(alias="to", description="ISO 8601 with a timezone. Exclusive.")]


async def read_connection(
    _: ReadAccess,
    db: Annotated[Database, Depends(get_db)],
) -> AsyncIterator[AsyncConnection]:
    """Depends on authentication on purpose: FastAPI resolves every dependency even after
    another one fails validation, so without this an invalid or unauthenticated request
    would still take a connection from the read pool. (Auth runs once per request: FastAPI
    caches dependency results.)"""
    async with db.read.connect() as conn:
        yield conn


Conn = Annotated[AsyncConnection, Depends(read_connection)]


def _snap(start: datetime, end: datetime, interval: Interval) -> tuple[datetime, datetime]:
    try:
        return snap(start, end, interval)
    except RangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


def _range(start: datetime, end: datetime) -> Range:
    return Range.model_validate({"from": start, "to": end})


@router.get(
    "/stats/summary",
    summary="Totals for a range",
    description="Reads the daily aggregate; the range is snapped to whole UTC days.",
)
async def get_summary(principal: ReadAccess, conn: Conn, start: From, end: To) -> Summary:
    start, end = _snap(start, end, "day")
    by_name = await queries.summary(conn, principal.site_id, start, end)
    pageviews, visitors = by_name.get("pageview", (0, 0))
    return Summary(
        range=_range(start, end),
        pageviews=pageviews,
        visitors=visitors,
        events={name: count for name, (count, _) in sorted(by_name.items())},
    )


@router.get(
    "/stats/timeseries",
    summary="Values per hour or per day",
    description=(
        "`interval=hour` reads the hourly aggregate (at most 31 days); `interval=day` reads "
        "the daily aggregate (at most 730 days). Empty buckets are returned as 0."
    ),
)
async def get_timeseries(
    principal: ReadAccess,
    conn: Conn,
    start: From,
    end: To,
    interval: Interval = "day",
    metric: Literal["pageviews", "visitors", "events"] = "pageviews",
) -> Timeseries:
    start, end = _snap(start, end, interval)
    points = await queries.timeseries(conn, principal.site_id, start, end, interval, metric)
    return Timeseries(
        range=_range(start, end),
        interval=interval,
        metric=metric,
        points=[Point(t=t, value=value) for t, value in points],
    )


@router.get(
    "/stats/breakdown",
    summary="Top values of a dimension",
    description="Reads the daily per-dimension aggregates; the range is snapped to UTC days.",
)
async def get_breakdown(
    principal: ReadAccess,
    conn: Conn,
    start: From,
    end: To,
    dimension: Dimension,
    metric: Literal["pageviews", "visitors"] = "pageviews",
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> Breakdown:
    start, end = _snap(start, end, "day")
    rows = await queries.breakdown(conn, principal.site_id, start, end, dimension, metric, limit)
    return Breakdown(
        range=_range(start, end),
        dimension=dimension,
        metric=metric,
        rows=[BreakdownRow(value=v, pageviews=p, visitors=u) for v, p, u in rows],
    )


@router.get("/stats/realtime", summary="Visitors in the last five minutes")
async def get_realtime(principal: ReadAccess, conn: Conn) -> Realtime:
    visitors = await queries.realtime_visitors(conn, principal.site_id)
    return Realtime(visitors=visitors, window_seconds=int(queries.REALTIME_WINDOW.total_seconds()))


@router.get(
    "/events",
    summary="Export raw events",
    description=(
        "Raw events in (ts, event_id) order with keyset pagination: pass `next_cursor` back "
        "as `cursor`. Visitor ids are never exported."
    ),
)
async def export_events(
    principal: ReadAccess,
    conn: Conn,
    start: From,
    end: To,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> EventPage:
    if start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "`from` must be before `to`")
    try:
        after = decode_cursor(cursor) if cursor else None
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid cursor.") from None
    rows = await queries.export(conn, principal.site_id, start, end, after, limit)
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1].ts, page[-1].event_id) if len(rows) > limit else None
    return EventPage(
        events=[ExportedEvent.model_validate(row._mapping) for row in page],
        next_cursor=next_cursor,
    )
