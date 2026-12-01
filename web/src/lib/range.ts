// Time ranges for the dashboard. Buckets are UTC (that is how the API aggregates), so all
// arithmetic here is in UTC too.

export type RangeKey = "24h" | "7d" | "30d" | "90d";
export type Interval = "hour" | "day";

export interface TimeRange {
  from: Date;
  to: Date; // exclusive
  interval: Interval;
}

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

export const RANGES: { key: RangeKey; label: string }[] = [
  { key: "24h", label: "24 hours" },
  { key: "7d", label: "7 days" },
  { key: "30d", label: "30 days" },
  { key: "90d", label: "90 days" },
];

function floorTo(date: Date, unit: number): number {
  return Math.floor(date.getTime() / unit) * unit;
}

/** The last N complete-or-current buckets, ending with the one that contains `now`. */
export function rangeFor(key: RangeKey, now: Date): TimeRange {
  if (key === "24h" || key === "7d") {
    const hours = key === "24h" ? 24 : 7 * 24;
    const end = floorTo(now, HOUR) + HOUR;
    return { from: new Date(end - hours * HOUR), to: new Date(end), interval: "hour" };
  }
  const days = key === "30d" ? 30 : 90;
  const end = floorTo(now, DAY) + DAY;
  return { from: new Date(end - days * DAY), to: new Date(end), interval: "day" };
}

export function toQuery(range: TimeRange): { from: string; to: string } {
  return { from: range.from.toISOString(), to: range.to.toISOString() };
}
