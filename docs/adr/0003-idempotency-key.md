# 3. Make ingest idempotent on (site_id, event_id, ts)

- Status: accepted
- Code: unique index in `0002_events_hypertable.py`; `ON CONFLICT … DO NOTHING` in `src/beacon/ingest/writers.py`

## Context

Trackers retry. `fetch` can fail after the server has already stored the events, the
tracker then falls back to `sendBeacon` with the same body, and mobile networks drop
responses. Without deduplication every retry inflates pageviews.

## Decision

* The client generates `event_id` (`crypto.randomUUID()`) and `ts` for every event, and
  resends both unchanged on retry.
* A unique index on `(site_id, event_id, ts)` plus `INSERT … ON CONFLICT DO NOTHING` stores
  each event once. The API reports how many events were new and how many were duplicates.
* `ts` is in the key because TimescaleDB requires every unique index on a hypertable to
  include the partitioning column: uniqueness is enforced per chunk.

## Alternatives

* **`event_id` alone:** not allowed on a hypertable (see above).
* **A hash of the event's content:** two genuine identical pageviews in the same second
  would collapse into one.
* **Deduplicating in application memory or Redis:** lost on restart, not shared between
  replicas, and an extra service. The database already has the data and the locking.

## Consequences

* Duplicates are only detected when `ts` is identical. The tracker always sends both, but
  a client that omits `ts` and lets a server stamp it would get a different `ts` per
  retry, so **retries could not be deduplicated**. That is why `ts` is required.
* Concurrent duplicate inserts are safe: the second transaction waits for the first one's
  index entry, then skips the row. This is tested with four overlapping batches sent at
  the same time (`test_concurrent_overlapping_batches_store_each_event_once`).
* Random UUIDs scatter index inserts. The write benchmark's flattening at about 10k
  events/s per connection is probably partly this; time-ordered UUIDs (v7) would be a
  cheap experiment.
