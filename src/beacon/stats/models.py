"""Response models for the read API."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from beacon.schema import BREAKDOWN_DIMENSIONS

type Dimension = Literal["path", "referrer_host", "utm_source", "browser", "os", "device"]
assert set(Dimension.__value__.__args__) == set(BREAKDOWN_DIMENSIONS)  # noqa: S101 - kept in sync


class Range(BaseModel):
    from_: datetime = Field(alias="from", description="Inclusive, snapped to the bucket.")
    to: datetime = Field(description="Exclusive, snapped to the bucket.")


class Summary(BaseModel):
    range: Range
    pageviews: int
    visitors: int = Field(description="Sum of daily unique visitors over the range.")
    events: dict[str, int] = Field(description="Count per event name, including pageview.")


class Point(BaseModel):
    t: datetime = Field(description="Start of the bucket (UTC).")
    value: int


class Timeseries(BaseModel):
    range: Range
    interval: Literal["hour", "day"]
    metric: Literal["pageviews", "visitors", "events"]
    points: list[Point]


class BreakdownRow(BaseModel):
    value: str | None = Field(description="null means none (e.g. direct traffic, no utm).")
    pageviews: int
    visitors: int


class Breakdown(BaseModel):
    range: Range
    dimension: Dimension
    metric: Literal["pageviews", "visitors"]
    rows: list[BreakdownRow]


class Realtime(BaseModel):
    visitors: int
    window_seconds: int


class ExportedEvent(BaseModel):
    event_id: uuid.UUID
    ts: datetime
    received_at: datetime
    name: str
    path: str
    referrer_host: str | None
    utm_source: str | None
    utm_medium: str | None
    utm_campaign: str | None
    browser: str
    os: str
    device: str


class EventPage(BaseModel):
    events: list[ExportedEvent]
    next_cursor: str | None = Field(
        description="Pass as `cursor` for the next page; null at the end."
    )
