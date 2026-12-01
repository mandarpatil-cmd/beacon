"""Read queries. Aggregated stats come from the continuous aggregates; only realtime and
the export read the raw hypertable, and always with a time bound so TimescaleDB can skip
every chunk outside it.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import DateTime, Interval, Row, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection

from beacon.schema import breakdown_views, events, stats_daily, stats_hourly
from beacon.stats.ranges import STEP
from beacon.stats.ranges import Interval as BucketInterval

type Metric = Literal["pageviews", "visitors", "events"]
type BreakdownMetric = Literal["pageviews", "visitors"]

REALTIME_WINDOW = timedelta(minutes=5)


async def summary(
    conn: AsyncConnection, site_id: uuid.UUID, start: datetime, end: datetime
) -> dict[str, tuple[int, int]]:
    """{event name: (events, visitors)} from the daily aggregate."""
    rows = await conn.execute(
        select(stats_daily.c.name, func.sum(stats_daily.c.events), func.sum(stats_daily.c.visitors))
        .where(
            stats_daily.c.site_id == site_id,
            stats_daily.c.bucket >= start,
            stats_daily.c.bucket < end,
        )
        .group_by(stats_daily.c.name)
    )
    return {name: (int(count), int(visitors)) for name, count, visitors in rows}


async def timeseries(
    conn: AsyncConnection,
    site_id: uuid.UUID,
    start: datetime,
    end: datetime,
    interval: BucketInterval,
    metric: Metric,
) -> list[tuple[datetime, int]]:
    """One point per bucket in [start, end), zero-filled by joining a generated series."""
    view = stats_hourly if interval == "hour" else stats_daily
    value = func.sum(view.c.visitors if metric == "visitors" else view.c.events)
    totals = select(view.c.bucket, value.label("value")).where(
        view.c.site_id == site_id, view.c.bucket >= start, view.c.bucket < end
    )
    if metric != "events":
        totals = totals.where(view.c.name == "pageview")
    totals_sq = totals.group_by(view.c.bucket).subquery()

    step = STEP[interval]
    series = (
        func.generate_series(
            literal(start, DateTime(timezone=True)),
            literal(end - step, DateTime(timezone=True)),
            literal(step, Interval()),
        )
        .table_valued("t")
        .render_derived()
    )
    rows = await conn.execute(
        select(series.c.t, func.coalesce(totals_sq.c.value, 0))
        .select_from(series.outerjoin(totals_sq, totals_sq.c.bucket == series.c.t))
        .order_by(series.c.t)
    )
    return [(t, int(v)) for t, v in rows]


async def breakdown(
    conn: AsyncConnection,
    site_id: uuid.UUID,
    start: datetime,
    end: datetime,
    dimension: str,
    metric: BreakdownMetric,
    limit: int,
) -> list[tuple[str | None, int, int]]:
    """Top values of one dimension: (value, pageviews, visitors), best first."""
    view = breakdown_views[dimension]
    pageviews = func.sum(view.c.pageviews).label("pageviews")
    visitors = func.sum(view.c.visitors).label("visitors")
    order = visitors if metric == "visitors" else pageviews
    rows = await conn.execute(
        select(view.c.value, pageviews, visitors)
        .where(view.c.site_id == site_id, view.c.day >= start, view.c.day < end)
        .group_by(view.c.value)
        .order_by(order.desc(), view.c.value.asc().nulls_last())
        .limit(limit)
    )
    return [(value, int(p), int(v)) for value, p, v in rows]


async def realtime_visitors(conn: AsyncConnection, site_id: uuid.UUID) -> int:
    """Distinct visitors in the last five minutes, from raw events. Bounding `ts` by
    `now() - interval` lets TimescaleDB exclude every chunk except the newest."""
    query = select(func.count(events.c.visitor_id.distinct())).where(
        events.c.site_id == site_id,
        events.c.name == "pageview",
        events.c.ts >= func.now() - literal(REALTIME_WINDOW, Interval()),
    )
    count: int = (await conn.execute(query)).scalar_one()
    return count


EXPORT_COLUMNS = [c for c in events.c if c.name not in {"visitor_id", "site_id"}]
"""visitor_id is internal: exporting it would let a downstream system link visits."""


async def export(
    conn: AsyncConnection,
    site_id: uuid.UUID,
    start: datetime,
    end: datetime,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> Sequence[Row[Any]]:
    """Up to `limit + 1` rows in (ts, event_id) order; the extra row signals another page."""
    query = select(*EXPORT_COLUMNS).where(
        events.c.site_id == site_id, events.c.ts >= start, events.c.ts < end
    )
    if after is not None:
        query = query.where(tuple_(events.c.ts, events.c.event_id) > tuple_(*after))
    rows = await conn.execute(query.order_by(events.c.ts, events.c.event_id).limit(limit + 1))
    return rows.all()
