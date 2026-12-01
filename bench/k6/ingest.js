// HTTP ingest load test. Run through bench/run_http.py, which creates the site and key.
// Closed model: VUS virtual users send back-to-back requests for DURATION, so the result
// is the throughput the API sustains at that concurrency, and the latency it costs.
import http from "k6/http";
import { check } from "k6";
import { Counter } from "k6/metrics";

const BATCH = Number(__ENV.BATCH || 1);
const ENDPOINT = `${__ENV.API_URL || "http://api:8000"}/v1/events`;
const KEY = __ENV.KEY;
const accepted = new Counter("events_accepted");

export const options = {
  scenarios: {
    ingest: {
      executor: "constant-vus",
      vus: Number(__ENV.VUS || 32),
      duration: __ENV.DURATION || "60s",
    },
  },
  summaryTrendStats: ["avg", "min", "med", "p(95)", "p(99)", "max"],
};

const PATHS = ["/", "/pricing", "/blog", "/docs", "/about", "/blog/launch"];
const USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

function uuid() {
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === "x" ? r : (r & 3) | 8).toString(16);
  });
}

export default function () {
  const ts = new Date().toISOString();
  const events = [];
  for (let i = 0; i < BATCH; i++) {
    events.push({ event_id: uuid(), ts, url: `https://k6.example${PATHS[i % PATHS.length]}`, referrer: null });
  }
  const response = http.post(ENDPOINT, JSON.stringify({ key: KEY, events }), {
    headers: { "Content-Type": "text/plain", "User-Agent": USER_AGENT, Origin: "https://k6.example" },
  });
  check(response, { "status is 200": (r) => r.status === 200 });
  if (response.status === 200) accepted.add(response.json("accepted"));
}

// The summary goes to stdout as one JSON line: k6 runs as a non-root user and cannot write
// into the bind-mounted repository on every host, and stdout needs no cleanup.
export function handleSummary(data) {
  return { stdout: JSON.stringify(data) + "\n" };
}
