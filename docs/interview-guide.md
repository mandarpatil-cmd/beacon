# Interview guide

For each resume bullet: the five questions an interviewer is most likely to ask, with honest
answers that point at the code. Answer the question first, then the evidence, then the
limitation. Volunteering a weakness before you are asked is a strength.

---

## Bullet 1: "Built a cookieless analytics API in FastAPI & TimescaleDB with daily-salted HMAC visitor IDs"

**1. How do you count unique visitors without cookies?**
For each event: `visitor_id = first 8 bytes of HMAC-SHA256(salt_of_that_UTC_day, site_id | ip | user_agent)`,
stored as a bigint. The same browser on the same IP gets the same id all day, so
`count(DISTINCT visitor_id)` per day is a unique-visitor count.
→ `src/beacon/privacy.py::visitor_id`, [ADR 5](adr/0005-cookieless-visitor-hashing.md).

**2. Why HMAC with a rotating salt instead of just hashing IP + UA?**
The IPv4 space is small: a plain hash can be reversed by hashing all 4 billion addresses. A
secret key makes that impossible, and rotating it daily, then *deleting* old salts, means that
not even I (with full database access) can link Monday's visitor to Tuesday's. Salts are
deleted once their day can no longer receive events (`oldest_needed_day`). The IP is used
only in memory; it is never stored or logged (uvicorn's access log is disabled for that reason).

**3. Two API replicas start a new day at the same moment. Do they use different salts?**
No. `SaltStore.salt_for` does `INSERT … ON CONFLICT (day) DO NOTHING` and then `SELECT`s
the salt. The unique key makes one insert win, and the other waits and then reads the winner.
Tested with eight concurrent "replicas" → `tests/integration/test_salts.py`.

**4. Where does the IP come from? Can a client fake it?**
From the socket. `X-Forwarded-For` is honoured only if the direct peer is in
`BEACON_TRUSTED_PROXIES`, walking the header right to left and skipping our own proxies.
Otherwise anyone could send a random header per request and inflate visitor counts. I
checked it through nginx in compose: three requests with three spoofed IPs counted as one
visitor. → `src/beacon/ingest/http.py::client_ip`, `tests/unit/test_client_ip.py`.

**5. What are the weaknesses?**
- Visitors over several days are the *sum of daily uniques*: the same person on two days
  counts twice. It is a consequence of the privacy design, and the API says so.
- People behind one NAT with an identical browser count as one; switching from Wi-Fi to
  mobile data counts as two. Daily uniques are an estimate.
- Bot detection is the user-agent parser's list plus headless browsers; a bot with a real
  browser UA gets through. A production system would add rate limiting at the edge.

---

## Bullet 2: "Cut a 30-day top-pages query from 1,230 ms to 2.4 ms (520x) with TimescaleDB continuous aggregates"

**1. What is a continuous aggregate, and why is it faster?**
A materialised view that TimescaleDB keeps up to date incrementally: a refresh policy
recomputes only the time buckets whose raw data changed. The query reads one pre-aggregated
row per path per day (30 days × about 200 paths) instead of scanning about 900k raw events and
computing distinct visitors per path per day. → migration `0003_continuous_aggregates.py`,
EXPLAIN plans in `bench/results/explain/`.

**2. Is the comparison fair?**
I made it as fair as I could. Both queries compute the same thing (visitors = sum of daily
distinct visitors), the benchmark checks that both return identical rows, both are warm
(3 warm-up runs, median of 20), and the raw query has its proper index
`(site_id, ts DESC)`. The dataset is 10M synthetic events over 90 days with skewed traffic;
the measured site holds 2.7M of them. One caveat: 23 of the 30 days were compressed, which
changes the raw query's cost (less I/O, more CPU for decompression). I didn't measure an
uncompressed baseline, so I can't say which way that cuts. → `bench/queries.py`.

**3. Why one aggregate per dimension instead of one big aggregate?**
Distinct counts don't add up. From an aggregate grouped by path *and* browser you can sum
pageviews per path, but not unique visitors per path: someone who used two browsers would be
counted twice. So there is one daily aggregate per dimension, and daily totals come from raw
events, not from the hourly aggregate. → [ADR 2](adr/0002-continuous-aggregates.md).

**4. What happens to an event that arrives 2 days late?**
It is accepted (the ingest window is 72 h) and lands in an uncompressed chunk (compression
starts at 7 days). The refresh policies recompute the last 4 days, so the next run
(≤ 15 min hourly, ≤ 1 h daily) includes it. This chain, 72 h < 4 d < 7 d < 90 d, is checked
when settings load, again by `/readyz` against the *live* policies, and in tests. Events newer
than the last refresh are visible immediately through real-time aggregation
(`materialized_only = false`, which I set explicitly because on 2.32.1 the default is true).

**5. What are the weaknesses?**
- Synthetic data: uniform within days and generated by SQL, so real traffic patterns could
  change the absolute numbers. The *ratio* comes from the amount of data read, which holds.
- Refreshing all eight aggregates over 10M rows took 134 s. Fine for periodic policies,
  but more dimensions mean more refresh work.
- Day boundaries are UTC; per-site time zones are not supported.

---

## Bullet 3: "Benchmarked 4 Postgres insert strategies; chose unnest at 10.4k events/s, 14x faster than row-by-row"

**1. What were the four strategies?**
Row-by-row `INSERT … ON CONFLICT DO NOTHING`; asyncpg `executemany`; a single
`INSERT … SELECT * FROM unnest($1::timestamptz[], …)` where every column is one array
parameter; and `COPY` into a temporary staging table followed by `INSERT … ON CONFLICT`
(COPY cannot skip duplicates itself). → `src/beacon/ingest/writers.py`.

**2. Why did unnest win, and why not COPY, the "fastest" bulk path?**
unnest is one statement and one round trip for the whole batch. It was fastest or tied from
10 events up, and it returns the inserted row count, so the API can report duplicates.
COPY only caught up at 500+ events and was 2.4x slower for a single event, because it needs
four statements (create the temp table, truncate, copy, insert). executemany was ruled out
on correctness: asyncpg's `executemany` doesn't report row counts.
→ [ADR 4](adr/0004-write-strategy.md), BENCHMARKS.md.

**3. How did you make the benchmark trustworthy?**
It runs inside the compose network (not through Docker Desktop's port forwarding, which
would penalise the round-trip-heavy strategies). Each batch is timed from BEGIN to COMMIT in
its own transaction, like the API. Cells are warmed up and repeated three times in shuffled
order, so drift (autovacuum, new chunks) doesn't favour one strategy. Every result file
records the CPU, Docker limits, versions and git commit, and BENCHMARKS.md is generated from
those files, never typed. A test checks that all four strategies store identical rows.

**4. How is ingest idempotent, and what happens with concurrent retries?**
The client sends an `event_id` (UUID) and `ts`. A unique index on `(site_id, event_id, ts)`
plus `ON CONFLICT DO NOTHING` stores each event once. `ts` has to be in the key because
TimescaleDB requires unique indexes to include the partitioning column. Concurrent duplicates
are safe: the second transaction waits on the index entry, then skips the row. Tested with
four overlapping batches sent at once. → [ADR 3](adr/0003-idempotency-key.md).

**5. What surprised you, and what would you change?**
- For a **single event**, the tracker's usual case, unnest was about 15 % *slower* than a
  plain INSERT (1.86 vs 1.58 ms). I kept one code path; a single-row fast path is easy if it
  ever matters.
- Throughput levelled off at about 10k events/s per connection whatever the strategy, probably
  because of maintaining the unique index on random UUIDs, plus WAL. I didn't isolate it.
  UUIDv7 (time-ordered) would be my next experiment.
- 10.4k events/s is per database connection, below HTTP. Through the API, a single
  1-CPU replica did 10,188 events/s with batches of 100 but only 381 requests/s with single
  events. The latency at 32 clients is mostly queueing for one CPU (Little's law:
  32 / 381 ≈ 84 ms, close to the 80 ms median). That is an inference; I didn't profile it.

---

## Questions about the project as a whole

**Why not ClickHouse / Kafka / Redis?** At this scale Postgres with TimescaleDB gives
time partitioning, compression, retention and incremental aggregates in one database, and the
idempotent write needs transactions. Every extra system is something to operate and explain.

**How would you scale it?** API replicas are stateless (salts and keys are cached per process
but stored in the database), so add containers behind a proxy, and watch connections: 25
`max_connections` in compose, 10 per replica ([ADR 8](adr/0008-async-stack-and-pooling.md)).
Past that: PgBouncer, a larger database, then a queue in front of ingest (which would make
202 Accepted the honest status code).

**What did testing catch?** Three real bugs: migration downgrades racing TimescaleDB's own
refresh jobs ("tuple concurrently deleted"); unauthenticated stats requests still taking a
connection from the read pool, because FastAPI resolves every dependency even after one
fails validation; and the `to` query parameter being exposed as `end`.

**How do you know it works?** 174 Python tests (98 % branch coverage, integration tests on a
real TimescaleDB), 6 tracker tests in a Node sandbox, 11 dashboard tests, mypy strict, and a
clean-clone run of the README quickstart. CI runs the same commands. **Be honest:** say
whether you have seen CI pass on GitHub.

**What was AI-assisted?** Answer truthfully about how you built it; the commit trailers show
it was co-authored with an AI assistant. What matters is that you can explain every decision
above, so read the ADRs and the code paths they point to.
