import { describe, expect, it } from "vitest";
import {
  formatClock,
  formatDate,
  formatDuration,
  formatHeartRate,
  formatHours,
  formatMonth,
  formatPace,
  formatTotalKm,
  formatWeekday,
  runTitle,
} from "../src/lib/format";

describe("formatPace", () => {
  it("writes M'SS\" per km", () => {
    expect(formatPace(344)).toBe(`5'44"`);
    expect(formatPace(300)).toBe(`5'00"`);
    expect(formatPace(65)).toBe(`1'05"`);
    expect(formatPace(359.6)).toBe(`6'00"`);
  });
  it("shows -- without a pace", () => {
    expect(formatPace(null)).toBe("--");
    expect(formatPace(0)).toBe("--");
    expect(formatPace(Number.NaN)).toBe("--");
  });
});

describe("formatDuration", () => {
  it("uses H:MM:SS above an hour and M:SS below", () => {
    expect(formatDuration(3725)).toBe("1:02:05");
    expect(formatDuration(1505)).toBe("25:05");
    expect(formatDuration(59.6)).toBe("1:00");
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(null)).toBe("--");
  });
});

describe("other formats", () => {
  it("formats totals, heart rate, dates", () => {
    expect(formatTotalKm(1234.56)).toBe("1,235");
    expect(formatTotalKm(885.41)).toBe("885");
    expect(formatTotalKm(86.44)).toBe("86.4");
    expect(formatTotalKm(null)).toBe("0");
    expect(formatHours(45296)).toBe("12.6");
    expect(formatHours(0)).toBe("0");
    expect(formatHeartRate(155.4)).toBe("155");
    expect(formatHeartRate(null)).toBe("--");
    expect(formatDate("2026-05-03")).toBe("2026.05.03");
    expect(formatMonth("2026-04")).toBe("2026年4月");
    expect(formatClock("2026-05-03T06:41:00+08:00")).toBe("06:41");
    expect(formatWeekday("2026-12-31")).toBe("周四");
  });
  it("names a run by the time of day, indoor first", () => {
    expect(runTitle("2026-05-03T06:41:00+08:00", false)).toBe("晨跑");
    expect(runTitle("2026-05-03T21:10:00+08:00", false)).toBe("夜跑");
    expect(runTitle("2026-05-03T06:41:00+08:00", true)).toBe("室内跑");
  });
});
