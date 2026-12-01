import { useCallback, useEffect, useState } from "react";
import { ApiError, getJson, type Breakdown, type Dimension, type Metric, type Realtime, type Summary, type Timeseries } from "./api";
import { BarList } from "./components/BarList";
import { Connect } from "./components/Connect";
import { TimeChart } from "./components/TimeChart";
import { parseCredentials, toHash, type Credentials } from "./lib/credentials";
import { formatFull } from "./lib/format";
import { RANGES, rangeFor, toQuery, type RangeKey } from "./lib/range";

const METRICS: { key: Metric; label: string }[] = [
  { key: "pageviews", label: "Pageviews" },
  { key: "visitors", label: "Visitors" },
  { key: "events", label: "All events" },
];

const BREAKDOWNS: { dimension: Dimension; title: string }[] = [
  { dimension: "path", title: "Pages" },
  { dimension: "referrer_host", title: "Referrers" },
  { dimension: "utm_source", title: "Campaigns (utm_source)" },
  { dimension: "browser", title: "Browsers" },
  { dimension: "os", title: "Operating systems" },
  { dimension: "device", title: "Devices" },
];

interface Data {
  summary: Summary;
  timeseries: Timeseries;
  breakdowns: Record<string, Breakdown>;
}

const REALTIME_POLL_MS = 10_000;

export function App() {
  const [credentials, setCredentials] = useState<Credentials | null>(() => parseCredentials(location.hash));
  const [rangeKey, setRangeKey] = useState<RangeKey>("30d");
  const [metric, setMetric] = useState<Metric>("pageviews");
  const [data, setData] = useState<Data | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [realtime, setRealtime] = useState<number | null>(null);

  const disconnect = useCallback((message: string) => {
    history.replaceState(null, "", location.pathname);
    setCredentials(null);
    setData(null);
    setError(message);
  }, []);

  useEffect(() => {
    if (!credentials) return;
    const controller = new AbortController();
    const range = rangeFor(rangeKey, new Date());
    const query = toQuery(range);
    setLoading(true);
    // Keep showing the previous data while the new range loads (no skeleton flash).
    Promise.all([
      getJson<Summary>(credentials, "stats/summary", query, controller.signal),
      getJson<Timeseries>(credentials, "stats/timeseries", { ...query, interval: range.interval, metric }, controller.signal),
      ...BREAKDOWNS.map(({ dimension }) =>
        getJson<Breakdown>(credentials, "stats/breakdown", { ...query, dimension, limit: "8" }, controller.signal),
      ),
    ])
      .then(([summary, timeseries, ...breakdowns]) => {
        setData({
          summary: summary as Summary,
          timeseries: timeseries as Timeseries,
          breakdowns: Object.fromEntries((breakdowns as Breakdown[]).map((b) => [b.dimension, b])),
        });
        setError(null);
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        if (reason instanceof ApiError && (reason.status === 401 || reason.status === 404)) {
          disconnect(`${reason.message} Check the site ID and read key.`);
        } else {
          setError(reason instanceof Error ? reason.message : "Could not reach the API.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [credentials, rangeKey, metric, disconnect]);

  useEffect(() => {
    if (!credentials) return;
    let cancelled = false;
    const poll = () => {
      if (document.hidden) return; // no polling in background tabs
      getJson<Realtime>(credentials, "stats/realtime")
        .then((r) => !cancelled && setRealtime(r.visitors))
        .catch(() => !cancelled && setRealtime(null));
    };
    poll();
    const timer = setInterval(poll, REALTIME_POLL_MS);
    document.addEventListener("visibilitychange", poll);
    return () => {
      cancelled = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [credentials]);

  if (!credentials) {
    return (
      <Connect
        error={error}
        onConnect={(c) => {
          history.replaceState(null, "", toHash(c));
          setError(null);
          setCredentials(c);
        }}
      />
    );
  }

  const otherEvents = Object.entries(data?.summary.events ?? {}).filter(([name]) => name !== "pageview");
  const rangeLabel = RANGES.find((r) => r.key === rangeKey)?.label ?? "";

  return (
    <div className="page">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true" />
          <h1>Beacon</h1>
          <span className="site-id" title={credentials.site}>
            site {credentials.site.slice(0, 8)}
          </span>
        </div>
        <p className="live" aria-live="polite">
          <span className="live-dot" aria-hidden="true" />
          <strong>{realtime === null ? "–" : formatFull(realtime)}</strong>
          <span>{realtime === 1 ? "visitor" : "visitors"} in the last 5 minutes</span>
        </p>
      </header>

      <div className="filters" role="toolbar" aria-label="Filters">
        <div className="segmented" role="radiogroup" aria-label="Time range">
          {RANGES.map((r) => (
            <button key={r.key} role="radio" aria-checked={r.key === rangeKey} onClick={() => setRangeKey(r.key)}>
              {r.label}
            </button>
          ))}
        </div>
        <label className="select">
          Chart
          <select value={metric} onChange={(e) => setMetric(e.target.value as Metric)}>
            {METRICS.map((m) => (
              <option key={m.key} value={m.key}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        {loading && data && <span className="updating">Updating…</span>}
      </div>

      {error && (
        <p className="banner" role="alert">
          {error}
        </p>
      )}

      {!data ? (
        <p className="loading">{loading ? "Loading…" : ""}</p>
      ) : (
        <main>
          <section className="tiles" aria-label="Totals">
            <div className="card tile">
              <h2>Pageviews</h2>
              <p className="hero">{formatFull(data.summary.pageviews)}</p>
              <p className="sub">Last {rangeLabel}</p>
            </div>
            <div className="card tile">
              <h2>Visitors</h2>
              <p className="hero">{formatFull(data.summary.visitors)}</p>
              <p className="sub">Sum of daily unique visitors</p>
            </div>
            <div className="card tile">
              <h2>Custom events</h2>
              {otherEvents.length === 0 ? (
                <p className="sub">None in this range. Send one with <code>window.beacon("signup")</code>.</p>
              ) : (
                <ul className="event-list">
                  {otherEvents.map(([name, count]) => (
                    <li key={name}>
                      <span>{name}</span>
                      <strong>{formatFull(count)}</strong>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="card">
            <h2 className="card-title">
              {METRICS.find((m) => m.key === metric)?.label} per {data.timeseries.interval} (UTC)
            </h2>
            <TimeChart
              title={METRICS.find((m) => m.key === metric)?.label ?? ""}
              points={data.timeseries.points}
              interval={data.timeseries.interval}
            />
          </section>

          <section className="breakdowns" aria-label="Breakdowns">
            {BREAKDOWNS.map(({ dimension, title }) => (
              <BarList key={dimension} title={title} breakdown={data.breakdowns[dimension] ?? null} />
            ))}
          </section>

          <footer className="footnote">
            Cookieless: visitors are counted with a daily-rotating salt, so a person on two days counts twice, and
            visitors over a range are the sum of each day's unique visitors. Days and hours are UTC.
          </footer>
        </main>
      )}
    </div>
  );
}
