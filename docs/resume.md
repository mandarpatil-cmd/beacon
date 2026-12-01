# Resume bullets

Paste-ready for a LaTeX resume (already escaped). Each is at most 100 characters as rendered,
starts with a past-tense verb, and uses only numbers that appear in
[BENCHMARKS.md](../BENCHMARKS.md), which is generated from `bench/results/*.json`.

```latex
\item Built a cookieless analytics API in FastAPI \& TimescaleDB with daily-salted HMAC visitor IDs
\item Cut a 30-day top-pages query from 1,230 ms to 2.4 ms (520x) with TimescaleDB continuous aggregates
\item Benchmarked 4 Postgres insert strategies; chose unnest at 10.4k events/s, 14x faster than row-by-row
```

## Evidence for every claim

| Bullet | Claim | Source |
|---|---|---|
| 1 | FastAPI, TimescaleDB, daily-salted HMAC visitor IDs | `src/beacon/privacy.py` (`visitor_id`, `SaltStore`), [ADR 5](adr/0005-cookieless-visitor-hashing.md), `tests/unit/test_privacy.py`, `tests/integration/test_salts.py` |
| 1 | "cookieless" | `src/beacon/static/beacon.js`; `tests/js/tracker.test.mjs` makes cookie and storage access throw |
| 2 | 1,230 ms → 2.4 ms, 520x | BENCHMARKS.md → *Query latency*, row `top_paths_30d`: raw median 1229.74 ms, aggregate median 2.36 ms, 521.1x (rounded down to 520x); same answer: yes. Plans in `bench/results/explain/` |
| 2 | "30-day top-pages query" | `bench/queries.py`, query `top_paths_30d_*`: busiest site (2.7M of 10M events), last 30 UTC days |
| 3 | 4 strategies | `src/beacon/ingest/writers.py`, [ADR 4](adr/0004-write-strategy.md) |
| 3 | 10.4k events/s | BENCHMARKS.md → *Write strategies*, batch 500, unnest: 10,372 events/s at the median |
| 3 | 14x row-by-row | same table, batch 500: 10,372 / 757 = 13.7, rounded to 14x |

## Say this when you quote a number

All numbers are from one laptop (Ryzen 7 7840HS) under Docker Desktop, with the database
container limited to 2 CPUs and 2 GB. They compare approaches with each other; they are not
production capacity figures. The 10.4k events/s is per database connection, measured below
the HTTP layer. Through the API, one 1-CPU replica sustained 10,188 events/s with batches of
100 and 381 requests/s with single events (also in BENCHMARKS.md).
