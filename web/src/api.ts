import type { Credentials } from "./lib/credentials";
import type { Interval } from "./lib/range";

export type Metric = "pageviews" | "visitors" | "events";
export type Dimension = "path" | "referrer_host" | "utm_source" | "browser" | "os" | "device";

interface Range {
  from: string;
  to: string;
}

export interface Summary {
  range: Range;
  pageviews: number;
  visitors: number;
  events: Record<string, number>;
}

export interface Timeseries {
  range: Range;
  interval: Interval;
  metric: Metric;
  points: { t: string; value: number }[];
}

export interface Breakdown {
  range: Range;
  dimension: Dimension;
  rows: { value: string | null; pageviews: number; visitors: number }[];
}

export interface Realtime {
  visitors: number;
  window_seconds: number;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** The dashboard is served from the same origin as the API (nginx proxies /v1), so there
 * is no CORS and the read key is sent only to Beacon. */
export async function getJson<T>(
  credentials: Credentials,
  path: string,
  params: Record<string, string> = {},
  signal?: AbortSignal,
): Promise<T> {
  const query = new URLSearchParams(params).toString();
  const response = await fetch(`/v1/sites/${credentials.site}/${path}${query ? `?${query}` : ""}`, {
    headers: { Authorization: `Bearer ${credentials.key}` },
    signal,
  });
  if (!response.ok) {
    // Errors are RFC 9457 problem documents; fall back to the status text if not.
    const problem = await response.json().catch(() => null);
    throw new ApiError(response.status, problem?.detail ?? response.statusText);
  }
  return (await response.json()) as T;
}
