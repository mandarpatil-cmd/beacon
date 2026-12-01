# 4. Write event batches with `INSERT … SELECT FROM unnest(…)`

- Status: accepted
- Evidence: [BENCHMARKS.md → Write strategies](../../BENCHMARKS.md#write-strategies-database-level), `bench/results/write_strategies.json`

## Context

`POST /v1/events` stores 1 to 500 events per request. The write must be idempotent on
`(site_id, event_id, ts)` (retries are expected), and the API must report how many events
were new and how many were duplicates. Postgres offers several ways to write many rows, and
the fastest one depends on batch size, so we measured instead of guessing.

## Options

All four are in `src/beacon/ingest/writers.py`, use asyncpg directly, and are tested to store
identical rows (`tests/integration/test_ingest.py::test_every_write_strategy_stores_the_same_rows`).

1. **Row-by-row INSERT … ON CONFLICT DO NOTHING.** One network round trip per event.
2. **executemany.** One prepared INSERT, executed for every row in a pipeline.
3. **unnest.** One statement: each column is sent as an array parameter, and
   `INSERT … SELECT * FROM unnest($1::timestamptz[], …) ON CONFLICT DO NOTHING` turns the
   arrays back into rows.
4. **COPY into a temporary staging table, then INSERT … ON CONFLICT DO NOTHING.** COPY
   is Postgres's fastest bulk-load path, but it cannot skip duplicates itself, hence the
   staging table.

## Results (median batch latency → events per second, one connection)

| Batch | row-by-row | executemany | unnest | COPY → staging |
|---:|---:|---:|---:|---:|
| 1 | 606 | **635** | 538 | 203 |
| 10 | 744 | 2,340 | **3,118** | 1,560 |
| 100 | 753 | 4,433 | **8,187** | 6,651 |
| 500 | 757 | 4,750 | **10,372** | 10,236 |
| 1000 | 775 | 4,887 | 10,398 | **10,649** |

## Decision

Use **unnest** (the default `BEACON_WRITE_STRATEGY`).

* It is the fastest, or within measurement noise of the fastest, at every batch size from 10
  up: 1.8× executemany and 11× row-by-row at 100 events.
* It is a single statement, so a batch costs one round trip whatever its size.
* It returns the inserted row count, so the API can report duplicates. **executemany cannot
  do this** (asyncpg's `executemany` returns no row counts), which rules it out on correctness
  grounds whatever its speed.
* COPY only catches up at 500+ events, is 2.4× slower for a single event (it needs four
  statements: create-if-missing, truncate, copy, insert), and keeps temporary-table state on
  every pooled connection.

## Consequences and surprises

* **For single-event batches unnest is about 15 % slower** than a plain INSERT (1.86 ms vs
  1.58 ms median). The tracker usually sends exactly one pageview per request, so this is the
  most common case. The gap is about 0.3 ms per request, and at batch size 1 the cost is
  dominated by the transaction itself (all strategies are 1.6–1.9 ms). We accept it for one
  code path instead of two. If profiling ever shows it matters, a single-row VALUES fast path
  is a small change.
* Throughput levels off at about 10,000 events/s per connection from 500 events up, whatever
  the strategy. That points to a shared cost, most likely maintaining the
  `(site_id, event_id, ts)` unique index with random UUIDs and WAL writes in a 2-CPU
  container. The benchmark does not isolate this. More connections (the API's pool) raise
  total throughput; see the HTTP benchmark.
* The strategy is a setting (`BEACON_WRITE_STRATEGY`) only so the benchmarks can compare them
  end to end; there is no operational reason to change it.
