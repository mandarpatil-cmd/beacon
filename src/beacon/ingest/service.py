"""Validating, enriching and storing a batch of events (no HTTP concerns)."""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon.ingest.models import RawEvent, Rejection
from beacon.ingest.writers import EventRow, Writer
from beacon.normalize import parse_page_url, referrer_host
from beacon.privacy import SaltStore, visitor_id
from beacon.useragent import MAX_USER_AGENT_LENGTH, parse_user_agent


@dataclass(slots=True)
class IngestResult:
    accepted: int = 0
    duplicates: int = 0
    rejected: list[Rejection] = field(default_factory=list)
    dropped_bots: int = 0


def _reason(error: ValidationError) -> str:
    first = error.errors(include_url=False)[0]
    location = ".".join(str(part) for part in first["loc"])
    return f"{location}: {first['msg']}" if location else first["msg"]


class IngestService:
    def __init__(
        self,
        engine: AsyncEngine,
        salts: SaltStore,
        writer: Writer,
        ingest_window: timedelta,
        future_tolerance: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._salts = salts
        self._writer = writer
        self._ingest_window = ingest_window
        self._future_tolerance = future_tolerance
        self._clock = clock

    async def ingest(
        self, site_id: uuid.UUID, events: Sequence[dict[str, Any]], ip: str, user_agent: str
    ) -> IngestResult:
        result = IngestResult()
        client = parse_user_agent(user_agent)
        if client.is_bot:
            result.dropped_bots = len(events)
            return result

        now = self._clock()
        oldest, newest = now - self._ingest_window, now + self._future_tolerance
        hashed_user_agent = user_agent[:MAX_USER_AGENT_LENGTH]
        rows: list[EventRow] = []
        for index, raw in enumerate(events):
            try:
                event = RawEvent.model_validate(raw)
                page = parse_page_url(event.url)
            except ValidationError as exc:
                result.rejected.append(Rejection(index=index, reason=_reason(exc)))
                continue
            except ValueError as exc:
                result.rejected.append(Rejection(index=index, reason=f"url: {exc}"))
                continue
            ts = event.ts.astimezone(UTC)
            if not oldest <= ts <= newest:
                result.rejected.append(
                    Rejection(index=index, reason="ts: outside the accepted time window")
                )
                continue
            salt = await self._salts.salt_for(ts.date())
            rows.append(
                EventRow(
                    ts=ts,
                    site_id=site_id,
                    event_id=event.event_id,
                    name=event.name,
                    path=page.path,
                    referrer_host=referrer_host(event.referrer, page.host),
                    utm_source=page.utm_source,
                    utm_medium=page.utm_medium,
                    utm_campaign=page.utm_campaign,
                    browser=client.browser,
                    os=client.os,
                    device=client.device,
                    visitor_id=visitor_id(salt, site_id, ip, hashed_user_agent),
                )
            )

        if rows:
            async with self._engine.begin() as conn:
                inserted = await self._writer(conn, rows)
            # Writers that cannot count (executemany) report everything as accepted.
            result.accepted = len(rows) if inserted is None else inserted
            result.duplicates = len(rows) - result.accepted
        return result
