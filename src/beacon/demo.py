"""Demo data: a site with 30 days of synthetic traffic, so a fresh clone shows a populated
dashboard (`docker compose --profile demo up`).

The history is inserted directly (it is older than the 72 h ingest window, which the API
would rightly reject) and is clearly synthetic: it exists to show the dashboard, never to
produce numbers anyone should quote. Live traffic from the demo page goes through the real
ingest endpoint.
"""

import math
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon import sites
from beacon.ingest.writers import EventRow, write_unnest
from beacon.keys import KeyKind
from beacon.schema import events
from beacon.schema import sites as sites_table

DEMO_DOMAIN = "demo.beacon.localhost"
DAYS = 30
AGGREGATES = (
    "stats_hourly", "stats_daily", "stats_daily_path", "stats_daily_referrer_host",
    "stats_daily_utm_source", "stats_daily_browser", "stats_daily_os", "stats_daily_device",
)  # fmt: skip

PAGES = [
    ("/", 30),
    ("/pricing", 14),
    ("/docs", 12),
    ("/blog", 8),
    ("/blog/launch", 9),
    ("/docs/install", 7),
    ("/about", 4),
    ("/signup", 6),
    ("/blog/cookieless-analytics", 5),
]
REFERRERS = [
    (None, 45),
    ("google.com", 25),
    ("news.ycombinator.com", 10),
    ("github.com", 8),
    ("reddit.com", 6),
    ("duckduckgo.com", 6),
]
CAMPAIGNS = [(None, 85), ("newsletter", 9), ("launch-tweet", 6)]
CLIENTS = [  # (browser, os, device, weight)
    ("Chrome", "Windows", "desktop", 30),
    ("Chrome", "Mac OS X", "desktop", 12),
    ("Safari", "Mac OS X", "desktop", 10),
    ("Firefox", "Windows", "desktop", 6),
    ("Edge", "Windows", "desktop", 7),
    ("Mobile Safari", "iOS", "mobile", 16),
    ("Chrome Mobile", "Android", "mobile", 14),
    ("Mobile Safari", "iOS", "tablet", 5),
]


@dataclass(frozen=True)
class DemoSite:
    site_id: uuid.UUID
    write_key: str
    read_key: str
    events_seeded: int


def _pick[T](rng: random.Random, options: list[tuple[T, int]]) -> T:
    values: list[T] = [value for value, _ in options]
    return rng.choices(values, weights=[weight for _, weight in options])[0]


class _Random(random.Random):
    def poisson_like(self, mean: float) -> int:
        """A cheap Poisson-ish draw (normal approximation, clipped at 0)."""
        return max(0, round(self.gauss(mean, math.sqrt(max(mean, 1)))))


def synthetic_events(site_id: uuid.UUID, now: datetime, rng: _Random) -> list[EventRow]:
    """Visits with a daily curve (quiet nights, busy afternoons UTC), quieter weekends and
    gentle growth; each visitor views 1-5 pages a few minutes apart."""
    rows: list[EventRow] = []
    start = (now - timedelta(days=DAYS)).replace(minute=0, second=0, microsecond=0)
    hour = start
    while hour < now - timedelta(hours=1):
        growth = 1 + 0.6 * (hour - start) / timedelta(days=DAYS)
        daily = 0.25 + 0.75 * math.sin(math.pi * ((hour.hour - 4) % 24) / 24) ** 2
        weekend = 0.6 if hour.weekday() >= 5 else 1.0
        for _ in range(rng.poisson_like(9 * growth * daily * weekend)):
            visitor = rng.getrandbits(63)
            browser, os_family, device = rng.choices(
                [c[:3] for c in CLIENTS], weights=[c[3] for c in CLIENTS]
            )[0]
            referrer, campaign = _pick(rng, REFERRERS), _pick(rng, CAMPAIGNS)
            ts = hour + timedelta(seconds=rng.uniform(0, 3600))
            for page in range(rng.choice([1, 1, 2, 2, 3, 5])):
                rows.append(
                    EventRow(
                        ts=ts,
                        site_id=site_id,
                        event_id=uuid.uuid4(),
                        name="pageview",
                        path=_pick(rng, PAGES),
                        referrer_host=referrer if page == 0 else None,
                        utm_source=campaign if page == 0 else None,
                        utm_medium="email" if campaign == "newsletter" and page == 0 else None,
                        utm_campaign=campaign if page == 0 else None,
                        browser=browser,
                        os=os_family,
                        device=device,
                        visitor_id=visitor,
                    )
                )
                ts += timedelta(seconds=rng.uniform(20, 240))
            if rng.random() < 0.06:
                rows.append(
                    EventRow(
                        ts,
                        site_id,
                        uuid.uuid4(),
                        "signup",
                        "/signup",
                        None,
                        None,
                        None,
                        None,
                        browser,
                        os_family,
                        device,
                        visitor,
                    )
                )
        hour += timedelta(hours=1)
    return rows


async def seed_demo(engine: AsyncEngine, origin: str, now: datetime | None = None) -> DemoSite:
    now = now or datetime.now(UTC)
    async with engine.begin() as conn:
        existing = (
            await conn.execute(select(sites_table.c.id).where(sites_table.c.domain == DEMO_DOMAIN))
        ).scalar_one_or_none()
        if existing is None:
            site = await sites.create_site(conn, "Beacon demo", DEMO_DOMAIN, [origin])
            site_id = site.id
        else:
            site_id = existing
        already_seeded = await conn.scalar(
            select(events.c.event_id).where(events.c.site_id == site_id).limit(1)
        )
        rows = [] if already_seeded else synthetic_events(site_id, now, _Random(42))
        for start in range(0, len(rows), 5000):
            await write_unnest(conn, rows[start : start + 5000])
        # Keys are shown once, so every run prints new ones.
        write_key = await sites.create_api_key(conn, site_id, KeyKind.WRITE)
        read_key = await sites.create_api_key(conn, site_id, KeyKind.READ)

    # Materialise history up to the start of the current day/hour only. Everything newer,
    # including clicks on the demo page right now, is served by real-time aggregation.
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    this_hour = now.replace(minute=0, second=0, microsecond=0)
    async with engine.execution_options(isolation_level="AUTOCOMMIT").connect() as conn:
        for view in AGGREGATES:
            until = this_hour if view == "stats_hourly" else today
            await conn.execute(
                text(
                    f"CALL refresh_continuous_aggregate('{view}', NULL, "
                    "CAST(:until AS timestamptz))"
                ),
                {"until": until},
            )
    return DemoSite(site_id, write_key.plaintext, read_key.plaintext, len(rows))
