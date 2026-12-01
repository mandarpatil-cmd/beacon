import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon.ingest.models import MAX_BATCH, MAX_BODY_BYTES
from beacon.schema import events as events_table
from tests.helpers import TestSite, app_client, create_test_site, make_settings

FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.1; rv:132.0) Gecko/20100101 Firefox/132.0"
GOOGLEBOT = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"


@pytest.fixture
async def site(engine: AsyncEngine) -> TestSite:
    return await create_test_site(engine)


@pytest.fixture
async def client(migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    async with app_client(make_settings(migrated_url)) as client:
        client.headers["user-agent"] = FIREFOX
        yield client


def event(site: TestSite, **overrides: Any) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "ts": datetime.now(UTC).isoformat(),
        "url": f"https://{site.domain}/pricing",
        **overrides,
    }


async def stored(engine: AsyncEngine, site: TestSite) -> list[Row[Any]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            select(events_table).where(events_table.c.site_id == site.id).order_by("ts")
        )
        return list(result.all())


async def post(
    client: httpx.AsyncClient, site: TestSite, events: list[dict[str, Any]], **kwargs: Any
) -> httpx.Response:
    return await client.post("/v1/events", json={"key": site.write_key, "events": events}, **kwargs)


async def test_counts_accepted_duplicate_and_rejected_events(
    client: httpx.AsyncClient, site: TestSite, engine: AsyncEngine
) -> None:
    now = datetime.now(UTC)
    first, second, third = event(site), event(site), event(site)
    batch = [
        first,
        second,
        event(site, name="Bad Name!"),
        event(site, ts=(now - timedelta(hours=73)).isoformat()),
        event(site, ts=(now + timedelta(minutes=10)).isoformat()),
        event(site, url="/not-absolute"),
        event(site, ts="2026-12-01T10:00:00"),  # no timezone
        {"event_id": "nope", "url": "https://x.example/"},
    ]

    response = await post(client, site, batch)

    assert response.status_code == 200
    body = response.json()
    assert (body["accepted"], body["duplicates"], body["dropped_bots"]) == (2, 0, 0)
    reasons = {r["index"]: r["reason"] for r in body["rejected"]}
    assert set(reasons) == {2, 3, 4, 5, 6, 7}
    assert reasons[2].startswith("name:")
    assert reasons[3] == reasons[4] == "ts: outside the accepted time window"
    assert reasons[5].startswith("url:")
    assert reasons[6].startswith("ts:")

    retry = await post(client, site, [first, third])
    assert retry.json()["accepted"] == 1
    assert retry.json()["duplicates"] == 1
    assert len(await stored(engine, site)) == 3


async def test_a_duplicate_inside_one_batch_is_stored_once(
    client: httpx.AsyncClient, site: TestSite, engine: AsyncEngine
) -> None:
    same = event(site)
    body = (await post(client, site, [same, same])).json()
    assert (body["accepted"], body["duplicates"]) == (1, 1)
    assert len(await stored(engine, site)) == 1


async def test_events_are_enriched_and_no_ip_is_stored(
    client: httpx.AsyncClient, site: TestSite, engine: AsyncEngine
) -> None:
    await post(
        client,
        site,
        [
            event(
                site,
                name="signup",
                url=f"https://www.{site.domain}/docs?utm_source=hn&token=secret#install",
                referrer="https://news.ycombinator.com/item?id=1",
            ),
            event(site, referrer=f"https://{site.domain}/"),
        ],
    )
    rows = await stored(engine, site)
    by_name = {row.name: row for row in rows}
    signup = by_name["signup"]
    assert (signup.path, signup.utm_source, signup.referrer_host) == (
        "/docs",
        "hn",
        "news.ycombinator.com",
    )
    assert (signup.browser, signup.os, signup.device) == ("Firefox", "Mac OS X", "desktop")
    assert by_name["pageview"].referrer_host is None  # same-site navigation
    # Same browser, same IP, same day: one visitor.
    assert len({row.visitor_id for row in rows}) == 1
    # The test client's IP (127.0.0.1) appears nowhere in what is stored.
    assert all("127.0.0.1" not in str(value) for row in rows for value in row)


async def test_text_plain_and_query_string_key_are_accepted(
    client: httpx.AsyncClient, site: TestSite
) -> None:
    response = await client.post(
        f"/v1/events?key={site.write_key}",
        content=json.dumps({"events": [event(site)]}),
        headers={"content-type": "text/plain;charset=UTF-8"},
    )
    assert response.status_code == 200
    assert response.json()["accepted"] == 1


@pytest.mark.parametrize("key_kind", ["missing", "malformed", "read key", "unknown"])
async def test_requests_without_a_valid_write_key_are_401(
    client: httpx.AsyncClient, site: TestSite, key_kind: str
) -> None:
    key = {
        "missing": None,
        "malformed": "nope",
        "read key": site.read_key,
        "unknown": "bcn_w_" + "A" * 43,
    }[key_kind]
    response = await client.post("/v1/events", json={"key": key, "events": [event(site)]})
    assert response.status_code == 401


async def test_body_format_errors(client: httpx.AsyncClient, site: TestSite) -> None:
    not_json = await client.post(
        "/v1/events", content=b"{nope", headers={"content-type": "text/plain"}
    )
    wrong_type = await client.post(
        "/v1/events", content=b"{}", headers={"content-type": "application/xml"}
    )
    empty = await post(client, site, [])
    too_many = await post(client, site, [event(site)] * (MAX_BATCH + 1))
    assert (not_json.status_code, wrong_type.status_code) == (400, 415)
    assert (empty.status_code, too_many.status_code) == (422, 422)


async def test_oversized_bodies_are_413_with_or_without_content_length(
    client: httpx.AsyncClient,
) -> None:
    payload = b'{"events": [' + b" " * MAX_BODY_BYTES + b"]}"
    declared = await client.post(
        "/v1/events", content=payload, headers={"content-type": "application/json"}
    )

    async def chunks() -> AsyncIterator[bytes]:
        for start in range(0, len(payload), 16_384):
            yield payload[start : start + 16_384]

    streamed = await client.post(
        "/v1/events", content=chunks(), headers={"content-type": "application/json"}
    )
    assert "content-length" not in streamed.request.headers
    assert declared.status_code == streamed.status_code == 413


async def test_origin_is_checked_against_the_sites_allowlist(
    client: httpx.AsyncClient, site: TestSite
) -> None:
    async def with_origin(origin: str | None) -> int:
        headers = {"origin": origin} if origin else {}
        return (await post(client, site, [event(site)], headers=headers)).status_code

    assert await with_origin(site.origin) == 200
    assert await with_origin(None) == 200  # not a browser
    assert await with_origin("https://evil.example") == 403
    assert await with_origin("null") == 403  # sandboxed iframes, file:// pages


async def test_bot_traffic_is_dropped_and_counted(
    client: httpx.AsyncClient, site: TestSite, engine: AsyncEngine
) -> None:
    response = await post(
        client, site, [event(site), event(site)], headers={"user-agent": GOOGLEBOT}
    )
    assert response.json() == {"accepted": 0, "duplicates": 0, "rejected": [], "dropped_bots": 2}
    assert await stored(engine, site) == []


async def test_forwarded_for_is_used_only_from_trusted_proxies(
    migrated_url: str, site: TestSite, engine: AsyncEngine
) -> None:
    async def visitors(trusted: list[str]) -> int:
        settings = make_settings(migrated_url, trusted_proxies=trusted)
        async with app_client(settings) as client:
            for ip in ("198.51.100.1", "198.51.100.2"):
                await post(
                    client,
                    site,
                    [event(site)],
                    headers={"x-forwarded-for": ip, "user-agent": FIREFOX},
                )
        rows = await stored(engine, site)
        return len({row.visitor_id for row in rows[-2:]})

    # The in-process test client's socket address is 127.0.0.1.
    assert await visitors(trusted=[]) == 1  # header ignored: both look like 127.0.0.1
    assert await visitors(trusted=["127.0.0.1/32"]) == 2


async def test_concurrent_overlapping_batches_store_each_event_once(
    client: httpx.AsyncClient, site: TestSite, engine: AsyncEngine
) -> None:
    shared = [event(site) for _ in range(50)]
    batches = [shared + [event(site) for _ in range(10)] for _ in range(4)]

    responses = await asyncio.gather(*(post(client, site, batch) for batch in batches))

    accepted = sum(response.json()["accepted"] for response in responses)
    duplicates = sum(response.json()["duplicates"] for response in responses)
    assert accepted == 50 + 4 * 10
    assert duplicates == 3 * 50
    assert len(await stored(engine, site)) == 90


@pytest.mark.parametrize("strategy", ["row_by_row", "executemany", "unnest", "copy"])
async def test_every_write_strategy_stores_the_same_rows(
    migrated_url: str, engine: AsyncEngine, strategy: str
) -> None:
    site = await create_test_site(engine)
    batch = [event(site, url=f"https://{site.domain}/p{i}") for i in range(20)]
    async with app_client(make_settings(migrated_url, write_strategy=strategy)) as client:
        first = (await post(client, site, batch, headers={"user-agent": FIREFOX})).json()
        retry = (await post(client, site, batch, headers={"user-agent": FIREFOX})).json()

    assert first["accepted"] == 20
    if strategy == "executemany":
        # The driver cannot report row counts, so duplicates are invisible to the API.
        assert (retry["accepted"], retry["duplicates"]) == (20, 0)
    else:
        assert (retry["accepted"], retry["duplicates"]) == (0, 20)
    rows = await stored(engine, site)
    assert sorted(row.path for row in rows) == sorted(f"/p{i}" for i in range(20))


async def test_cors_is_open_for_ingest_and_closed_for_reads(client: httpx.AsyncClient) -> None:
    preflight = {
        "origin": "https://customer.example",
        "access-control-request-method": "POST",
        "access-control-request-headers": "content-type",
    }
    ingest = await client.options("/v1/events", headers=preflight)
    read = await client.options(
        f"/v1/sites/{uuid.uuid4()}/stats/summary",
        headers={**preflight, "access-control-request-method": "GET"},
    )
    assert ingest.status_code == 200
    assert ingest.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-origin" not in read.headers
