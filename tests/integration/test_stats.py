"""The read API over a small dataset whose answers are known by hand.

D-10 10:15  visitor 1  pageview /a                desktop
D-10 10:20  visitor 1  pageview /b                desktop
D-10 10:40  visitor 2  pageview /a  google.com    desktop
D-10 10:50  visitor 1  signup   /a                desktop
D-9         (nothing: must be zero-filled)
D-8  23:30  visitor 3  pageview /a                mobile
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from beacon.ingest.writers import EventRow, write_unnest
from beacon.schema import BREAKDOWN_DIMENSIONS
from tests.helpers import TestSite, app_client, create_test_site, make_settings

TODAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
D10, D9, D8, D7 = (TODAY - timedelta(days=n) for n in (10, 9, 8, 7))
AGGREGATES = ["stats_hourly", "stats_daily", *(f"stats_daily_{d}" for d in BREAKDOWN_DIMENSIONS)]


def row(site: TestSite, ts: datetime, visitor: int, **overrides: Any) -> EventRow:
    values: dict[str, Any] = {
        "ts": ts,
        "site_id": site.id,
        "event_id": uuid.uuid4(),
        "name": "pageview",
        "path": "/a",
        "referrer_host": None,
        "utm_source": None,
        "utm_medium": None,
        "utm_campaign": None,
        "browser": "Chrome",
        "os": "Windows",
        "device": "desktop",
        "visitor_id": visitor,
    }
    return EventRow(**(values | overrides))


async def insert(engine: AsyncEngine, rows: list[EventRow]) -> None:
    async with engine.begin() as conn:
        await write_unnest(conn, rows)


async def refresh_aggregates(url: str, until: datetime) -> None:
    """Materialise everything before `until`, like the refresh policies would (it cannot run
    inside a transaction, hence AUTOCOMMIT). Newer data is served by real-time aggregation."""
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        for view in AGGREGATES:
            await conn.execute(
                text(
                    f"CALL refresh_continuous_aggregate('{view}', NULL, "
                    "CAST(:until AS timestamptz))"
                ),
                {"until": until},
            )
    await engine.dispose()


@pytest.fixture(scope="module")
async def dataset(engine: AsyncEngine, migrated_url: str) -> TestSite:
    site = await create_test_site(engine)
    h = timedelta(hours=1)
    await insert(
        engine,
        [
            row(site, D10 + 10 * h + timedelta(minutes=15), 1),
            row(site, D10 + 10 * h + timedelta(minutes=20), 1, path="/b"),
            row(site, D10 + 10 * h + timedelta(minutes=40), 2, referrer_host="google.com"),
            row(site, D10 + 10 * h + timedelta(minutes=50), 1, name="signup"),
            row(site, D8 + 23 * h + timedelta(minutes=30), 3, browser="Firefox", device="mobile"),
        ],
    )
    await refresh_aggregates(migrated_url, until=TODAY)
    return site


@pytest.fixture
async def client(migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    async with app_client(make_settings(migrated_url, trusted_proxies=["127.0.0.1/32"])) as client:
        yield client


async def get(client: httpx.AsyncClient, site: TestSite, path: str, **params: Any) -> Any:
    response = await client.get(
        f"/v1/sites/{site.id}/{path}",
        params=params,
        headers={"authorization": f"Bearer {site.read_key}"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


async def test_summary(client: httpx.AsyncClient, dataset: TestSite) -> None:
    body = await get(client, dataset, "stats/summary", **{"from": iso(D10), "to": iso(D7)})
    assert body["pageviews"] == 4
    assert body["visitors"] == 3  # 2 on D-10 + 1 on D-8: the sum of daily uniques
    assert body["events"] == {"pageview": 4, "signup": 1}


@pytest.mark.parametrize(
    ("metric", "values"),
    [("pageviews", [3, 0, 1]), ("visitors", [2, 0, 1]), ("events", [4, 0, 1])],
)
async def test_daily_timeseries_is_zero_filled(
    client: httpx.AsyncClient, dataset: TestSite, metric: str, values: list[int]
) -> None:
    body = await get(
        client, dataset, "stats/timeseries", interval="day", metric=metric,
        **{"from": iso(D10), "to": iso(D7)},
    )  # fmt: skip
    assert [p["t"] for p in body["points"]] == [iso(D10), iso(D9), iso(D8)]
    assert [p["value"] for p in body["points"]] == values


async def test_hourly_timeseries(client: httpx.AsyncClient, dataset: TestSite) -> None:
    body = await get(
        client, dataset, "stats/timeseries", interval="hour", metric="events",
        **{"from": iso(D10), "to": iso(D9)},
    )  # fmt: skip
    values = [p["value"] for p in body["points"]]
    assert len(values) == 24
    assert values[10] == 4
    assert sum(values) == 4


async def test_ranges_are_snapped_and_echoed(client: httpx.AsyncClient, dataset: TestSite) -> None:
    body = await get(
        client, dataset, "stats/summary",
        **{"from": iso(D10 + timedelta(hours=10, minutes=30)), "to": iso(D9 + timedelta(hours=1))},
    )  # fmt: skip
    assert body["range"] == {"from": iso(D10), "to": iso(D8)}
    assert body["pageviews"] == 3  # the whole of D-10 is counted, as the range says


@pytest.mark.parametrize(
    ("dimension", "metric", "expected"),
    [
        ("path", "pageviews", [["/a", 3, 3], ["/b", 1, 1]]),
        ("referrer_host", "pageviews", [[None, 3, 2], ["google.com", 1, 1]]),
        ("device", "visitors", [["desktop", 3, 2], ["mobile", 1, 1]]),
        ("browser", "pageviews", [["Chrome", 3, 2], ["Firefox", 1, 1]]),
    ],
)
async def test_breakdowns(
    client: httpx.AsyncClient,
    dataset: TestSite,
    dimension: str,
    metric: str,
    expected: list[list[Any]],
) -> None:
    body = await get(
        client, dataset, "stats/breakdown", dimension=dimension, metric=metric,
        **{"from": iso(D10), "to": iso(D7)},
    )  # fmt: skip
    assert [[r["value"], r["pageviews"], r["visitors"]] for r in body["rows"]] == expected


async def test_breakdown_limit(client: httpx.AsyncClient, dataset: TestSite) -> None:
    body = await get(
        client, dataset, "stats/breakdown", dimension="path", limit=1,
        **{"from": iso(D10), "to": iso(D7)},
    )  # fmt: skip
    assert [r["value"] for r in body["rows"]] == ["/a"]


async def test_new_events_are_visible_before_any_refresh(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    """Real-time aggregation: everything after the last refresh is read from raw events."""
    site = await create_test_site(engine)
    event = {
        "event_id": str(uuid.uuid4()),
        "ts": iso(datetime.now(UTC)),
        "url": f"https://{site.domain}/",
    }
    response = await client.post("/v1/events", json={"key": site.write_key, "events": [event]})
    assert response.json()["accepted"] == 1

    body = await get(
        client, site, "stats/summary",
        **{"from": iso(TODAY), "to": iso(TODAY + timedelta(days=1))},
    )  # fmt: skip
    assert body["pageviews"] == 1


async def test_realtime_counts_distinct_visitors_in_the_last_five_minutes(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    site = await create_test_site(engine)
    now = datetime.now(UTC)
    for ip in ("198.51.100.1", "198.51.100.1", "198.51.100.2"):
        event = {"event_id": str(uuid.uuid4()), "ts": iso(now), "url": f"https://{site.domain}/"}
        await client.post(
            "/v1/events",
            json={"key": site.write_key, "events": [event]},
            headers={"x-forwarded-for": ip},
        )
    await insert(engine, [row(site, now - timedelta(minutes=10), visitor=999)])  # too old

    body = await get(client, site, "stats/realtime")
    assert body == {"visitors": 2, "window_seconds": 300}


async def test_export_pages_through_every_event_exactly_once(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    site = await create_test_site(engine)
    base = datetime.now(UTC) - timedelta(hours=1)
    rows = [row(site, base + timedelta(seconds=i // 2), visitor=i) for i in range(25)]
    await insert(engine, rows)  # pairs share a timestamp: the event_id breaks the tie

    seen: list[str] = []
    params: dict[str, Any] = {"from": iso(base), "to": iso(base + timedelta(hours=1)), "limit": 10}
    pages = 0
    while True:
        body = await get(client, site, "events", **params)
        pages += 1
        seen += [event["event_id"] for event in body["events"]]
        assert all("visitor_id" not in event for event in body["events"])
        if body["next_cursor"] is None:
            break
        params["cursor"] = body["next_cursor"]

    assert pages == 3
    assert sorted(seen) == sorted(str(r.event_id) for r in rows)
    assert len(seen) == len(set(seen))


async def test_read_errors(
    client: httpx.AsyncClient, dataset: TestSite, engine: AsyncEngine
) -> None:
    other = await create_test_site(engine)
    url = f"/v1/sites/{dataset.id}/stats/timeseries"
    auth = {"authorization": f"Bearer {dataset.read_key}"}
    year = {"from": iso(D10 - timedelta(days=365)), "to": iso(D7)}

    too_long_hourly = await client.get(url, params={**year, "interval": "hour"}, headers=auth)
    naive = await client.get(
        url, params={"from": "2026-01-01T00:00:00", "to": iso(D7)}, headers=auth
    )
    reversed_range = await client.get(url, params={"from": iso(D7), "to": iso(D10)}, headers=auth)
    other_key = await client.get(
        url, params=year, headers={"authorization": f"Bearer {other.read_key}"}
    )
    bad_cursor = await client.get(
        f"/v1/sites/{dataset.id}/events",
        params={"from": iso(D10), "to": iso(D7), "cursor": "garbage"},
        headers=auth,
    )
    assert too_long_hourly.status_code == 422
    assert "too large" in too_long_hourly.text
    assert (naive.status_code, reversed_range.status_code) == (422, 422)
    assert other_key.status_code == 404
    assert bad_cursor.status_code == 422
