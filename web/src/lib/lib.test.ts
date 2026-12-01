import { describe, expect, it } from "vitest";
import { credentialsError, parseCredentials, toHash } from "./credentials";
import { formatBucket, formatCompact, formatDimensionValue } from "./format";
import { rangeFor, toQuery } from "./range";
import { labelIndexes, nearestIndex, niceTicks } from "./scale";

const SITE = "2f7c3a1e-8b2d-4c6f-9a1b-3d4e5f6a7b8c";
const KEY = `bcn_r_${"a".repeat(43)}`;

describe("rangeFor", () => {
  const now = new Date("2026-12-01T10:37:12Z");

  it("hourly ranges end with the current hour and are 24 or 168 buckets long", () => {
    const day = rangeFor("24h", now);
    expect(day.interval).toBe("hour");
    expect(day.to.toISOString()).toBe("2026-12-01T11:00:00.000Z");
    expect(day.from.toISOString()).toBe("2026-11-30T11:00:00.000Z");
    const week = rangeFor("7d", now);
    expect((week.to.getTime() - week.from.getTime()) / 3_600_000).toBe(168);
  });

  it("daily ranges are whole UTC days including today", () => {
    const month = rangeFor("30d", now);
    expect(month.interval).toBe("day");
    expect(toQuery(month)).toEqual({ from: "2026-11-02T00:00:00.000Z", to: "2026-12-02T00:00:00.000Z" });
    const quarter = rangeFor("90d", now);
    expect((quarter.to.getTime() - quarter.from.getTime()) / 86_400_000).toBe(90);
  });
});

describe("credentials", () => {
  it("are read from the fragment only when both parts are valid", () => {
    expect(parseCredentials(`#site=${SITE}&key=${KEY}`)).toEqual({ site: SITE, key: KEY });
    expect(parseCredentials(`#site=${SITE}&key=bcn_w_${"a".repeat(43)}`)).toBeNull(); // write key
    expect(parseCredentials(`#key=${KEY}`)).toBeNull();
    expect(parseCredentials("")).toBeNull();
  });

  it("round-trip through the fragment", () => {
    expect(parseCredentials(toHash({ site: SITE, key: KEY }))).toEqual({ site: SITE, key: KEY });
  });

  it("explain what is wrong", () => {
    expect(credentialsError("nope", KEY)).toMatch(/UUID/);
    expect(credentialsError(SITE, "bcn_w_x")).toMatch(/read key/);
    expect(credentialsError(SITE, KEY)).toBeNull();
  });
});

describe("format", () => {
  it("compacts large numbers only", () => {
    expect(formatCompact(999)).toBe("999");
    expect(formatCompact(1234)).toBe("1.2K");
    expect(formatCompact(2_500_000)).toBe("2.5M");
  });

  it("labels buckets in UTC", () => {
    expect(formatBucket("2026-12-01T00:00:00Z", "day")).toBe("Tue 1 Dec");
    expect(formatBucket("2026-12-01T09:00:00Z", "hour")).toBe("1 Dec, 09:00 UTC");
  });

  it("names missing dimension values", () => {
    expect(formatDimensionValue("referrer_host", null)).toBe("Direct / none");
    expect(formatDimensionValue("utm_source", null)).toBe("No campaign");
    expect(formatDimensionValue("path", "/pricing")).toBe("/pricing");
  });
});

describe("scale", () => {
  it("picks 1-2-5 steps that cover the maximum", () => {
    expect(niceTicks(0)).toEqual([0, 1]);
    expect(niceTicks(7)).toEqual([0, 2, 4, 6, 8]);
    expect(niceTicks(380)).toEqual([0, 100, 200, 300, 400]);
    const ticks = niceTicks(12_345);
    expect(ticks[ticks.length - 1]).toBeGreaterThanOrEqual(12_345);
  });

  it("snaps the crosshair to the nearest point and clamps at the edges", () => {
    expect(nearestIndex(0, 100, 11)).toBe(0);
    expect(nearestIndex(54, 100, 11)).toBe(5);
    expect(nearestIndex(-20, 100, 11)).toBe(0);
    expect(nearestIndex(500, 100, 11)).toBe(10);
  });

  it("thins x labels so they cannot collide", () => {
    expect(labelIndexes(5, 8)).toEqual([0, 1, 2, 3, 4]);
    expect(labelIndexes(168, 7).length).toBeLessThanOrEqual(7);
  });
});
