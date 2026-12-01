# Beacon

[![CI](https://github.com/mandarpatil-cmd/beacon/actions/workflows/ci.yml/badge.svg)](https://github.com/mandarpatil-cmd/beacon/actions/workflows/ci.yml)

**Self-hosted, cookieless web analytics.** A 2 KB tracker sends pageviews and custom events,
a FastAPI service validates and enriches them, and TimescaleDB stores them in a hypertable
with continuous aggregates for fast stats. It never stores IP addresses and sets no cookies.

```bash
docker compose --profile demo up --build      # then open the "Dashboard:" link it prints
```

[Architecture](docs/architecture.md) · [Benchmarks](BENCHMARKS.md) · [Design decisions (ADRs)](docs/adr/) · [Interview guide](docs/interview-guide.md) · API docs at `http://localhost:8000/docs`

---

## Why it exists

Most analytics either track people (cookies, stored IPs, cross-site profiles) or are SaaS you
cannot inspect. Beacon is a small, readable backend that answers the questions site owners
actually ask, namely traffic over time, top pages, referrers, campaigns, browsers, devices and
who is on the site right now, while being unable to recognise a visitor from one day to the next.

## What is in the box

| | |
|---|---|
| **Ingest** | `POST /v1/events`: batches of 1–500 events, `text/plain` (no CORS preflight) or JSON, 256 KB cap enforced on the stream, per-event validation with partial acceptance, idempotent on `(site_id, event_id, ts)`, Origin allowlist, bot filtering. |
| **Privacy** | `visitor_id` = HMAC-SHA256 with a **daily random salt** over site + IP + user agent. Salts are deleted once their day can no longer receive events, so ids cannot be linked across days by anyone. No IPs in the database or the logs. |
| **Storage** | TimescaleDB hypertable (1-day chunks), columnstore compression after 7 days, 90-day raw retention; 8 continuous aggregates (hourly, daily, and one per breakdown dimension) kept for 2 years, with real-time aggregation. |
| **Read API** | Summary, zero-filled timeseries (hour or day), breakdowns (path, referrer, utm_source, browser, OS, device), realtime visitors, raw export with keyset pagination. Bearer read keys; another site's key gets 404. |
| **Operations** | `/livez`, `/readyz` (DB within 1 s, migrations at head, **live storage policies checked against the time-window invariants**), Prometheus `/metrics` by route template, JSON logs with request IDs, RFC 9457 problem responses. |
| **Tooling** | Typer CLI for sites and keys (no admin HTTP API by design), Alembic migrations run as a one-off container, React dashboard, demo site, benchmarks that generate their own report. |

## Architecture

```mermaid
flowchart LR
    T["beacon.js<br/>on any website"] -- "text/plain JSON" --> I["POST /v1/events"]
    I -- "validate, enrich,<br/>hash visitor" --> H[("events hypertable")]
    H -- "refresh policies +<br/>real-time aggregation" --> C[("continuous aggregates")]
    D["Dashboard / API clients"] -- "Bearer read key" --> R["GET /v1/sites/{id}/stats/*"]
    R --> C
    R -. "realtime & export" .-> H
```

The design is driven by one chain of inequalities, checked at startup, at readiness and in tests:

**ingest window (72 h) < aggregate refresh window (4 days) < compress after (7 days) < raw retention (90 days)**

Late events always land in uncompressed chunks and are always re-materialised, and raw data
is never dropped while an aggregate might still need it. The full walkthrough, schema and
timeline are in [docs/architecture.md](docs/architecture.md).

## Quickstart

Requirements: Docker with Compose v2. Nothing else: the API, database, migrations and
dashboard all run in containers.

### 1. The demo (one command)

```bash
docker compose --profile demo up --build
```

When the `seed` service finishes it prints two links (or run `docker compose logs seed`):

```
Dashboard: http://localhost:8080/#site=…&key=bcn_r_…
Demo site: http://localhost:8080/demo/#key=bcn_w_…&api=http://localhost:8080
```

Open the dashboard to see 30 days of **synthetic** traffic. Open the demo site in another tab
and click around: each click is a real single-page-app pageview through `beacon.js`, and it
appears in the dashboard's realtime counter and today's numbers within seconds.

### 2. From scratch with curl

```bash
docker compose up --build -d          # db -> migrate (exits 0) -> api + dashboard

# create a site and keys (keys are shown once; store them)
docker compose exec api beacon site create "My blog" myblog.example --origin https://myblog.example
docker compose exec api beacon key create <SITE_ID> --kind write
docker compose exec api beacon key create <SITE_ID> --kind read

# send an event (the tracker does this from the browser)
curl -s http://localhost:8000/v1/events \
  -H 'content-type: text/plain' \
  -A 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36' \
  -d '{"key": "<WRITE_KEY>", "events": [{
        "event_id": "'"$(python3 -c 'import uuid; print(uuid.uuid4())')"'",
        "ts": "'"$(date -u +%Y-%m-%dT%H:%M:%SZ)"'",
        "url": "https://myblog.example/hello?utm_source=readme"}]}'
# {"accepted":1,"duplicates":0,"rejected":[],"dropped_bots":0}

# read it back: today so far (the range snaps outwards to whole UTC days)
curl -s "http://localhost:8000/v1/sites/<SITE_ID>/stats/summary?from=$(date -u +%Y-%m-%d)T00:00:00Z&to=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  -H "Authorization: Bearer <READ_KEY>"
# {"range":{"from":"…T00:00:00Z","to":"…T00:00:00Z"},"pageviews":1,"visitors":1,"events":{"pageview":1}}
```

On PowerShell, use `[guid]::NewGuid()` and `(Get-Date).ToUniversalTime().ToString("s")+"Z"`
for the id and timestamp, or open http://localhost:8000/docs and use "Try it out".

### 3. Add the tracker to a site

```html
<script defer src="https://beacon.example.com/beacon.js" data-key="bcn_w_…"></script>
<!-- custom events: window.beacon("signup") -->
```

It sets no cookies and uses no storage. It sends with `fetch(..., {keepalive: true})` and
falls back to `navigator.sendBeacon`. Retries are safe because every event carries its own
`event_id`.

## API at a glance

| Method & path | Auth | Purpose |
|---|---|---|
| `POST /v1/events` | write key (body or `?key=`) | Ingest 1–500 events |
| `GET /v1/sites/{id}/stats/summary?from&to` | read key | Pageviews, visitors, events by name (UTC days) |
| `GET /v1/sites/{id}/stats/timeseries?from&to&interval&metric` | read key | Zero-filled series; `hour` ≤ 31 days, `day` ≤ 730 days |
| `GET /v1/sites/{id}/stats/breakdown?from&to&dimension&metric&limit` | read key | Top values of a dimension |
| `GET /v1/sites/{id}/stats/realtime` | read key | Distinct visitors in the last 5 minutes |
| `GET /v1/sites/{id}/events?from&to&limit&cursor` | read key | Raw export, keyset pagination, no visitor ids |
| `GET /beacon.js` | | The tracker (cached, ETag) |
| `GET /livez`, `/readyz`, `/metrics` | | Liveness, readiness, Prometheus |

`from` and `to` are ISO 8601 **with a timezone**. Ranges are `[from, to)`, snapped to whole
buckets, and the snapped range is returned. Every error is `application/problem+json` with a
`request_id`. Full schema with examples: `/docs` (Swagger UI) or `/openapi.json`.

**Visitors** are distinct `visitor_id`s among pageviews per UTC day. Over a multi-day range
the API returns the **sum of daily unique visitors**: salts rotate daily, so the same person
on two days cannot be recognised as one. That is the privacy guarantee, not a bug.

## Configuration

All settings are environment variables with the `BEACON_` prefix; [.env.example](.env.example)
documents every one. The important ones:

| Variable | Default | Notes |
|---|---|---|
| `BEACON_DATABASE_URL` | (required) | `postgresql+asyncpg://…` |
| `BEACON_WRITE_POOL_SIZE` / `BEACON_READ_POOL_SIZE` | 5 / 5 | Hard per-replica limits (no overflow); connection math in [ADR 8](docs/adr/0008-async-stack-and-pooling.md) |
| `BEACON_READ_STATEMENT_TIMEOUT` | `PT5S` | Server-side limit for stats queries |
| `BEACON_INGEST_WINDOW` | `PT72H` | Oldest accepted event; must be below the 4-day refresh window (validated) |
| `BEACON_FUTURE_TOLERANCE` | `PT5M` | Allowed client clock skew |
| `BEACON_TRUSTED_PROXIES` | `[]` | JSON list of CIDRs whose `X-Forwarded-For` is trusted |
| `BEACON_READ_CORS_ORIGINS` | `[]` | Browser origins allowed to call the read API |
| `BEACON_API_KEY_CACHE_TTL` | `PT60S` | Key cache; a revoked key stops working within this time |
| `BEACON_LOG_FORMAT` | `json` | `json` or `console` |

## Development

Requires [uv](https://docs.astral.sh/uv/), Docker (the integration tests start a real
TimescaleDB with testcontainers) and Node 22 (tracker tests and the dashboard).

```bash
uv sync                              # Python 3.13 environment from uv.lock
uv run poe check                     # ruff, format check, mypy --strict, pytest (90% gate), tracker tests
uv run poe audit                     # pip-audit on the exported lockfile
uv run pytest -m "not integration"   # unit tests only, no Docker
uv run alembic upgrade head          # migrate the database in .env
uv run beacon --help                 # the CLI

cd web && npm ci && npm run check    # dashboard: oxlint, tsc, vitest, build
```

CI (GitHub Actions) runs the same tasks plus the dashboard checks and a Docker build. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the layout and conventions.

### Benchmarks

Numbers live in [BENCHMARKS.md](BENCHMARKS.md). It is generated from the result files in
`bench/results/`, so nothing is typed by hand, and every result records the machine, Docker
limits, versions and commit it came from.

```bash
docker compose --profile bench run --rm bench python -m bench.write_strategies
uv run python -m bench.run_http
docker compose --profile bench run --rm bench python -m bench.queries
uv run python -m bench.report
```

## Limitations and future work

* **Laptop-scale numbers.** Benchmarks ran on one machine under Docker Desktop with small
  container limits. They compare approaches; they are not production capacity figures.
* **Visitors are daily estimates.** A shared NAT plus an identical browser build counts as
  one visitor; one person changing networks counts as two. No cross-day uniqueness, by design.
* **UTC only.** Days are UTC days. Per-site time zones would need buckets per offset.
* **Late events** inside the 72 h window appear in aggregates after the next refresh
  (≤ 15 min hourly, ≤ 1 h daily). New events appear immediately.
* **No rate limiting** in the app. It belongs at the edge proxy, where the real client IP is
  known and load can be shed before requests reach Python.
* Out of scope: user accounts and dashboard login (the read key is the credential), GeoIP,
  sessions, bounce rate and funnels, custom event properties, Kubernetes manifests.
* Possible next steps: time-ordered UUIDs (v7) for cheaper index inserts, a single-row
  insert fast path (see [ADR 4](docs/adr/0004-write-strategy.md)), OpenTelemetry tracing,
  a read-only container filesystem.

## License

[MIT](LICENSE)
