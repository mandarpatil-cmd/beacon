# 2. Serve stats from continuous aggregates: hourly and daily totals, plus one daily aggregate per dimension

- Status: accepted
- Code: `src/beacon/migrations/versions/0003_continuous_aggregates.py`, `src/beacon/stats/queries.py`
- Evidence: [BENCHMARKS.md → Query latency](../../BENCHMARKS.md#query-latency-raw-events-vs-continuous-aggregates)

## Context

Dashboards ask the same questions repeatedly: pageviews per day, visitors per hour, top
pages and referrers over the last 30 days. Answering from raw events scans every row in
the range every time. "Visitors" must be exact distinct counts (`visitor_id`) among
pageviews.

## Decision

Eight continuous aggregates, all bucketed in UTC:

* `stats_hourly` and `stats_daily`: per site and event name, `count(*)` and
  `count(DISTINCT visitor_id)`.
* `stats_daily_<dimension>` for `path`, `referrer_host`, `utm_source`, `browser`, `os`,
  `device`: per site, day and value, pageviews and distinct visitors (pageviews only).

Settings on every aggregate:

* `materialized_only = false`, set **explicitly**. On 2.32.1 the default is `true`
  (verified), which would hide everything newer than the last refresh.
* Created `WITH NO DATA` (materialising cannot run inside a migration's transaction).
* Refresh policy `start_offset = 4 days`, `end_offset = 1 hour` (hourly every 15 min,
  daily every hour), so any event accepted within the 72 h window is re-materialised.
* Retention 2 years.

## Why one aggregate per dimension

Distinct counts are not additive. From a single aggregate grouped by *every* dimension you
can sum pageviews per path, but you cannot get distinct visitors per path: a visitor who used
two browsers would be counted twice. One aggregate per dimension keeps each answer exact
and each aggregate small (one row per site, day and value). For the same reason
`stats_daily` is built from raw events, not rolled up from `stats_hourly` (hourly uniques
cannot be summed into daily uniques).

## Alternatives

* **Query raw events with good indexes:** simplest, and fine for small sites, but cost
  grows with traffic and range. Benchmarked: see the evidence link.
* **HyperLogLog sketches (timescaledb-toolkit):** mergeable approximate distincts, so one
  aggregate could serve every rollup. Rejected because the official image does not ship
  the toolkit, and exact counts are simpler to explain and test.
* **Hierarchical aggregates (daily on top of hourly):** cheaper refreshes, but would need
  sketches for visitors, as above.

## Consequences

* **Multi-day visitors = sum of daily uniques.** This is also forced by privacy (salts
  rotate daily, ADR 5), and the API documents it.
* Ranges for summary and breakdown snap to whole UTC days, and hourly timeseries to whole
  hours. The snapped range is returned in every response.
* Late events (older than the refresh watermark but inside 72 h) appear after the next
  policy refresh (at most 15 min for hourly, 1 h for daily). New events appear immediately
  through real-time aggregation (tested in `test_new_events_are_visible_before_any_refresh`).
* Per-site time zones are out of scope: they would need buckets per offset.
