import { describe, expect, it } from "vitest";
import { buildRetrainSpec } from "./scheduleSpec";

describe("buildRetrainSpec", () => {
  it("uses the experiment data source and never an iris sample", () => {
    const spec = buildRetrainSpec({ data_source_id: "ds-1" });
    expect(spec).toEqual({ plan: "compare", data_source_id: "ds-1" });
    expect(spec).not.toHaveProperty("sklearn_dataset");
  });
  it("omits the data source when the experiment has none", () => {
    expect(buildRetrainSpec({ data_source_id: null })).toEqual({
      plan: "compare",
    });
  });
});

import {
  intervalToSeconds,
  secondsToInterval,
  summarizeCron,
} from "./scheduleSpec";

describe("interval units", () => {
  it("converts to seconds and back with the largest exact unit", () => {
    expect(intervalToSeconds(6, "hours")).toBe(21600);
    expect(intervalToSeconds(2, "days")).toBe(172800);
    expect(secondsToInterval(3600)).toEqual({ value: 1, unit: "hours" });
    expect(secondsToInterval(172800)).toEqual({ value: 2, unit: "days" });
    expect(secondsToInterval(5400)).toEqual({ value: 90, unit: "minutes" });
    expect(secondsToInterval(90)).toBeNull();
  });
});

describe("summarizeCron", () => {
  it.each([
    ["* * * * *", { kind: "everyMinute" }],
    ["*/15 * * * *", { kind: "everyMinutes", count: 15 }],
    ["5 * * * *", { kind: "hourly", minute: 5 }],
    ["0 */6 * * *", { kind: "everyHours", count: 6, minute: 0 }],
    ["30 6 * * *", { kind: "daily", hour: 6, minute: 30 }],
    ["0 9 * * 1", { kind: "weekly", weekday: 1, hour: 9, minute: 0 }],
    ["0 9 * * 7", { kind: "weekly", weekday: 0, hour: 9, minute: 0 }],
    ["0 0 15 * *", { kind: "monthly", day: 15, hour: 0, minute: 0 }],
  ])("%s", (cron, expected) => {
    expect(summarizeCron(cron)).toEqual(expected);
  });

  it("returns null for expressions it cannot put into words", () => {
    for (const c of ["0 9 * * 1-5", "0 0 1 6 *", "*/0 * * * *", "0 25 * * *", "nope", ""]) {
      expect(summarizeCron(c)).toBeNull();
    }
  });
});
