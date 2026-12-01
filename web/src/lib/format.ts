import type { Interval } from "./range";

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const full = new Intl.NumberFormat("en");

/** 1234 -> "1.2K" for axes and tiles; exact values live in tooltips and the table view. */
export function formatCompact(value: number): string {
  return value < 1000 ? full.format(value) : compact.format(value);
}

export function formatFull(value: number): string {
  return full.format(value);
}

const hourLabel = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const dayLabel = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  weekday: "short",
  day: "numeric",
  month: "short",
});

/** Bucket labels are UTC because the buckets are UTC; the UI says so. */
export function formatBucket(iso: string, interval: Interval): string {
  const date = new Date(iso);
  return interval === "hour" ? `${hourLabel.format(date)} UTC` : dayLabel.format(date);
}

const dimensionNone: Record<string, string> = {
  referrer_host: "Direct / none",
  utm_source: "No campaign",
};

export function formatDimensionValue(dimension: string, value: string | null): string {
  return value ?? dimensionNone[dimension] ?? "(unknown)";
}
