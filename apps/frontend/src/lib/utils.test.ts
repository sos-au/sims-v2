import { describe, expect, it } from "vitest";

import {
  cn,
  formatDisplayDate,
  formatDisplayDateLong,
  formatDisplayDateTime,
  formatDisplayTime,
  getTodayIsoDate,
  toUtcNaiveDateTime,
} from "./utils";

describe("cn", () => {
  it("merges conditional classes and resolves Tailwind conflicts", () => {
    expect(cn("px-2", false && "hidden", "px-4")).toBe("px-4");
  });
});

describe("date display formatters", () => {
  it("formats date-only values with a written month without applying browser timezone", () => {
    expect(formatDisplayDate("2026-08-02", "America/Los_Angeles")).toBe(
      "02 Aug 2026",
    );
  });

  it("formats long dates with an unambiguous month name", () => {
    expect(formatDisplayDateLong("2026-08-02")).toBe("2 August 2026");
  });

  it("uses Australian date order for instants", () => {
    expect(formatDisplayDateTime("2026-08-02T14:30:00Z", "UTC")).toBe(
      "02 Aug 2026, 02:30 pm",
    );
  });

  it("treats offsetless ISO datetimes as UTC", () => {
    expect(
      formatDisplayDateTime("2026-08-02T23:30:00", "America/Los_Angeles"),
    ).toBe("02 Aug 2026, 04:30 pm");
    expect(
      formatDisplayDateTime("2026-08-02 23:30:00", "America/Los_Angeles"),
    ).toBe("02 Aug 2026, 04:30 pm");
  });

  it("converts centre-local end of day to UTC without an offset", () => {
    expect(toUtcNaiveDateTime("2026-08-02", "Australia/Melbourne")).toBe(
      "2026-08-02T13:59:59",
    );
  });

  it("converts centre-local start of day to UTC without an offset", () => {
    expect(toUtcNaiveDateTime("2026-08-02", "Australia/Melbourne", false)).toBe(
      "2026-08-01T14:00:00",
    );
  });

  it("gets current date in requested timezone", () => {
    expect(getTodayIsoDate("UTC")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("formats times with a fixed locale", () => {
    expect(formatDisplayTime("2026-08-02T14:30:00Z", "UTC")).toBe("02:30 pm");
  });

  it("returns null for missing or invalid values", () => {
    expect(formatDisplayDate(null)).toBeNull();
    expect(formatDisplayDate("not-a-date")).toBeNull();
    expect(formatDisplayDate("2026-02-31")).toBeNull();
    expect(toUtcNaiveDateTime("2026-02-31", "UTC")).toBeNull();
  });
});
