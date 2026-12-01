"""Prometheus metrics.

Labels use the *route template* (`/v1/sites/{site_id}/stats/summary`), never the raw
path: one series per site id would make cardinality grow without bound. Each container
runs one process, so the in-process registry is the whole truth for that replica (no
multiprocess mode needed).
"""

from prometheus_client import CollectorRegistry, Counter, Histogram
from prometheus_client.process_collector import ProcessCollector

REGISTRY = CollectorRegistry()
ProcessCollector(registry=REGISTRY)

HTTP_REQUESTS = Counter(
    "beacon_http_requests_total",
    "HTTP requests by method, route template and status code.",
    ["method", "route", "status"],
    registry=REGISTRY,
)
HTTP_DURATION = Histogram(
    "beacon_http_request_duration_seconds",
    "HTTP request duration by method and route template.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
    registry=REGISTRY,
)
INGESTED_EVENTS = Counter(
    "beacon_ingest_events_total",
    "Events received by outcome: accepted, duplicate, rejected or bot (dropped).",
    ["outcome"],
    registry=REGISTRY,
)
