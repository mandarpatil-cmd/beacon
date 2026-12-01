# 1. Store events in a TimescaleDB hypertable with 1-day chunks, columnstore after 7 days and 90-day retention

- Status: accepted
- Code: `src/beacon/migrations/versions/0002_events_hypertable.py`

## Context

Analytics data is append-mostly, always queried by time range, and loses value with age:
raw events matter for days, daily totals for years. We need cheap appends, fast range
scans for one site, compact storage for old data and automatic deletion, without running
a second database next to Postgres.

## Decision

* **PostgreSQL + TimescaleDB** (pinned `timescale/timescaledb:2.32.1-pg17`). `events` is a
  hypertable partitioned on `ts`.
* **1-day chunks.** Most queries ask for "the last N days", so whole chunks are excluded
  by the planner; daily chunks also line up with the 72 h ingest window, the 7-day
  compression boundary and the daily salt rotation. At the benchmark's 10M events over 90
  days a chunk holds about 110k rows, small enough for its indexes to stay in memory.
* **Columnstore (compression) after 7 days**, `segmentby = site_id`,
  `orderby = ts DESC`. Every query is for one site, so segmenting by site means a query
  decompresses only that site's batches; ordering by time makes min/max metadata prune
  batches inside a chunk.
* **Retention tiers:** raw events 90 days, continuous aggregates 2 years.
* **Indexes:** only `(site_id, ts DESC)` for range reads and the unique
  `(site_id, event_id, ts)` for idempotency (ADR 3). The default `ts` index is disabled
  (`create_default_indexes => false`): no query filters on time without a site.

## Alternatives

* **Plain Postgres with native partitioning:** possible, but compression, retention jobs
  and continuous aggregates would all have to be built by hand.
* **ClickHouse or another column store:** faster scans at huge scale, but a second
  database to operate, no transactions for the idempotent write, and more for a reviewer
  to learn. Our scale (single-node, millions of events a day at most) does not need it.
* **Weekly chunks:** fewer chunks, but the compression boundary would no longer line up
  with the 72 h late-arrival window (a chunk could hold both "still receiving late events"
  and "old enough to compress" data).

## Consequences

* The time windows must stay ordered (ingest 72 h < refresh 4 d < compress 7 d < retain
  90 d). This is enforced three times: in settings validation, in `/readyz` against the
  live policies, and in the schema-contract test. See `docs/architecture.md`.
* Verified on 2.32.1, not assumed: this version names compression "columnstore"
  (`enable_columnstore`, `add_columnstore_policy`); the old names still work as aliases.
