# Architecture

## Data flow

```mermaid
flowchart LR
    subgraph Browser["Visitor's browser"]
        T["beacon.js<br/>(no cookies, no storage)"]
    end
    subgraph API["Beacon API (FastAPI, one process per container)"]
        I["POST /v1/events<br/>size limit, key, Origin,<br/>per-event validation"]
        E["enrich<br/>path, referrer host, UTM,<br/>UA parse + bot check,<br/>daily-salted visitor_id"]
        R["GET /v1/sites/{id}/stats/*<br/>GET /v1/sites/{id}/events"]
    end
    subgraph DB["PostgreSQL 17 + TimescaleDB 2.32"]
        H[("events<br/>hypertable, 1-day chunks")]
        C[("8 continuous aggregates<br/>hourly / daily / per dimension")]
        S[("sites, api_keys,<br/>visitor_salts")]
    end
    D["Dashboard / curl<br/>(read key)"]

    T -- "text/plain JSON, keepalive<br/>(sendBeacon fallback)" --> I
    I --> E -- "write pool<br/>INSERT … SELECT unnest … ON CONFLICT DO NOTHING" --> H
    H -- "refresh policies<br/>(+ real-time aggregation)" --> C
    D --> R -- "read pool, 5 s timeout" --> C
    R -- "realtime + export only,<br/>always time-bounded" --> H
    I & R -. "key lookup (cached 60 s)" .-> S
```

### One ingest request, step by step

1. `read_body` streams the body and stops at 256 KB (`413`), whatever Content-Length says.
2. The envelope (`key`, 1–500 `events`) is parsed. Invalid JSON gives `400`; a bad
   envelope gives `422`.
3. The write key (body or `?key=`) is authenticated: prefix lookup, cached, then
   `compare_digest` on SHA-256 (`401`).
4. A browser `Origin` must be in the site's `allowed_origins` (`403`).
5. The client IP comes from the socket, or from `X-Forwarded-For` only via trusted proxies.
   The user agent is parsed (cached); bots are dropped and counted.
6. Each event is validated on its own (schema, URL, `ts` window); failures go into
   `rejected`.
7. For each event's UTC day the salt is fetched (cached; created race-safely on first
   use), and `visitor_id = HMAC(salt, site | ip | ua)[:8]`. The IP goes no further.
8. All valid rows are written in one statement and one transaction. `accepted` is the
   inserted row count; `duplicates` is valid minus inserted.

## Schema

```mermaid
erDiagram
    sites ||--o{ api_keys : has
    sites ||--o{ events : "site_id (logical)"
    sites {
        uuid id PK
        text name
        text domain UK
        text_array allowed_origins
        timestamptz created_at
    }
    api_keys {
        uuid id PK
        uuid site_id FK
        text kind "write | read"
        text prefix UK "lookup"
        bytea key_hash "SHA-256"
        timestamptz revoked_at
    }
    visitor_salts {
        date day PK
        bytea salt "deleted after the ingest window"
    }
    events {
        timestamptz ts "partition column"
        timestamptz received_at
        uuid site_id
        uuid event_id "unique with site_id, ts"
        text name "pageview | custom"
        text path
        text referrer_host
        text utm_source
        text utm_medium
        text utm_campaign
        text browser
        text os
        text device "desktop | mobile | tablet"
        bigint visitor_id
    }
```

`events.site_id` has no foreign key on purpose. The key lookup already guarantees the site
exists, and a foreign-key check on the hottest write path would cost an index probe per
row. It would also make deleting a site with compressed chunks harder.

## The time-window invariants

```
now ─────────────────────────────────────────────────────────────────────────────► past
│◄─ 72 h ─►│                                    accepted ingest window
│◄──── 4 days ────►│                            aggregate refresh window (start_offset)
│◄───────── 7 days ──────────►│                 still uncompressed (rowstore)
│◄──────────────────────────────── 90 days ─────────────────────────►│  raw retention
│◄──────────────────────────────────────── 2 years ───────────────────────────────►│  aggregates
```

**ingest window (72 h) < aggregate refresh window (4 days) < compress after (7 days) <
raw retention (90 days)**

| Invariant | What breaks without it |
|---|---|
| ingest < refresh | A late event lands outside the window the refresh policy recomputes and is never counted in the aggregates. |
| refresh < compress | Late events would land in compressed chunks, and refreshes would read data still being changed. |
| compress < retention | Data is compressed long before it is dropped; nothing inside the refresh window is ever dropped, so aggregates never lose rows. |
| salts kept while their day is inside the ingest window | Visitors for a late event could not be hashed consistently with the rest of that day. |

Enforced three times:

1. **Settings validation** (`beacon/config.py`): the app refuses to start if
   `BEACON_INGEST_WINDOW` is not shorter than the migrated refresh window.
2. **`/readyz`** (`beacon/api/health.py`) reads the *live* policies from
   `timescaledb_information.jobs` and reports not-ready if any `<` is broken, for example
   after someone changes a policy by hand. Tested by doing exactly that.
3. **Schema-contract tests** check every policy value the migrations promise.

## Where things live

| Path | Responsibility |
|---|---|
| `src/beacon/app.py` | App factory, lifespan (engines, caches), middleware and routers |
| `src/beacon/config.py`, `invariants.py` | Settings and the time-window rules |
| `src/beacon/db.py` | Read and write engines, connection math |
| `src/beacon/api/` | HTTP: health, ingest, stats, ops (metrics, tracker), errors, CORS, request context |
| `src/beacon/ingest/` | Body limits, client IP, validation and enrichment, the four writers |
| `src/beacon/normalize.py`, `useragent.py`, `privacy.py` | Enrichment and visitor hashing |
| `src/beacon/keys.py`, `auth.py`, `sites.py`, `cli.py` | Keys, authentication, site management |
| `src/beacon/stats/` | Range rules, cursors, read queries, response models |
| `src/beacon/migrations/` | Alembic env and hand-written migrations |
| `src/beacon/static/beacon.js` | The tracker |
| `bench/` | Benchmarks and the `BENCHMARKS.md` generator |
| `web/` | The dashboard (React + TypeScript), served by nginx |
