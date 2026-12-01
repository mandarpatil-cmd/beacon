"""Cookieless visitor counting with daily rotating salts.

    visitor_id = first 8 bytes of HMAC-SHA256(key = salt of the event's UTC day,
                                              message = site_id | ip | user_agent)

* The raw IP is used only as HMAC input in memory. It is never stored or logged.
* The salt is random per UTC day. While it exists, the same browser on the same day gets
  the same visitor_id, which makes daily unique visitors countable.
* Salts are deleted as soon as no more events for their day can be accepted (the day plus
  the ingest window). After that nobody, including the operator, can recompute or link
  those visitor_ids.
* Consequence (documented, not a bug): the same person on two days has two unrelated
  ids, so "visitors" over a multi-day range is the sum of daily unique visitors.
* site_id is part of the message, so one person gets unrelated ids on different sites.
"""

import hashlib
import hmac
import ipaddress
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon.schema import visitor_salts

SALT_BYTES = 32


def visitor_id(salt: bytes, site_id: uuid.UUID, ip: str, user_agent: str) -> int:
    """A signed 64-bit id (fits Postgres bigint). Inputs are fixed width up to the UA, so
    different (site, ip, ua) triples cannot produce the same message."""
    address = ipaddress.ip_address(ip)
    if isinstance(address, ipaddress.IPv4Address):
        address = ipaddress.IPv6Address(f"::ffff:{address}")  # always 16 bytes
    message = site_id.bytes + address.packed + user_agent.encode()
    digest = hmac.new(salt, message, hashlib.sha256).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def oldest_needed_day(now: datetime, ingest_window: timedelta) -> date:
    """Salts for days before this can be deleted: the oldest acceptable event is
    `now - ingest_window`, and it falls on this day."""
    return (now - ingest_window).astimezone(UTC).date()


class SaltStore:
    """Daily salts, created race-safely in the database and cached in-process."""

    def __init__(
        self,
        engine: AsyncEngine,
        ingest_window: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._ingest_window = ingest_window
        self._clock = clock
        self._cache: dict[date, bytes] = {}

    async def salt_for(self, day: date) -> bytes:
        cached = self._cache.get(day)
        if cached is not None:
            return cached

        oldest = oldest_needed_day(self._clock(), self._ingest_window)
        async with self._engine.begin() as conn:
            # Any replica may create today's salt first. ON CONFLICT DO NOTHING followed by
            # SELECT makes every replica end up with the one salt that won.
            await conn.execute(
                insert(visitor_salts)
                .values(day=day, salt=secrets.token_bytes(SALT_BYTES))
                .on_conflict_do_nothing(index_elements=["day"])
            )
            salt: bytes = (
                await conn.execute(select(visitor_salts.c.salt).where(visitor_salts.c.day == day))
            ).scalar_one()
            # Runs about once a day per replica (only on a cache miss).
            await conn.execute(delete(visitor_salts).where(visitor_salts.c.day < oldest))

        self._cache = {d: s for d, s in self._cache.items() if d >= oldest}
        self._cache[day] = salt
        return salt
