import { afterEach, describe, expect, it, vi } from "vitest";

import {
  cn,
  formatDisplayDate,
  formatDisplayDateLong,
  formatDisplayDateTime,
  formatDisplayTime,
  formatTimeRange,
  getDisplayTimeZone,
  getTodayIsoDate,
  setDisplayTimeZone,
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

  it("formats a same-day time range without repeating the date", () => {
    expect(
      formatTimeRange("2026-08-02T09:00:00Z", "2026-08-02T11:30:00Z", "UTC"),
    ).toBe("09:00 am – 11:30 am");
  });

  it("adds the end date in brackets when the range crosses midnight", () => {
    expect(
      formatTimeRange("2026-08-02T22:00:00Z", "2026-08-03T02:00:00Z", "UTC"),
    ).toBe("10:00 pm – 02:00 am (03 Aug 2026)");
  });

  it("compares range dates in the display time zone", () => {
    // 22:00 UTC and 02:00 UTC both fall on 03 Aug in Melbourne.
    expect(
      formatTimeRange(
        "2026-08-02T22:00:00Z",
        "2026-08-03T02:00:00Z",
        "Australia/Melbourne",
      ),
    ).toBe("08:00 am – 12:00 pm");
  });

  it("formats an open range as its start time only", () => {
    expect(formatTimeRange("2026-08-02T09:00:00Z", null, "UTC")).toBe(
      "09:00 am",
    );
  });

  it("returns null for missing or invalid values", () => {
    expect(formatDisplayDate(null)).toBeNull();
    expect(formatDisplayDate("not-a-date")).toBeNull();
    expect(formatDisplayDate("2026-02-31")).toBeNull();
    expect(toUtcNaiveDateTime("2026-02-31", "UTC")).toBeNull();
  });
});

describe("display time zone default", () => {
  afterEach(() => {
    setDisplayTimeZone(null);
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("formats instants in the database centre zone when no zone is passed", () => {
    setDisplayTimeZone("Australia/Melbourne");
    expect(formatDisplayDateTime("2026-08-02T14:30:00Z")).toBe(
      "03 Aug 2026, 12:30 am",
    );
    expect(formatDisplayDate("2026-08-02T14:30:00Z")).toBe("03 Aug 2026");
    expect(formatDisplayTime("2026-08-02T14:30:00Z")).toBe("12:30 am");
  });

  it("lets an explicit zone override the default", () => {
    setDisplayTimeZone("Australia/Melbourne");
    expect(formatDisplayTime("2026-08-02T14:30:00Z", "UTC")).toBe("02:30 pm");
  });

  it("keeps date-only values on their calendar date", () => {
    setDisplayTimeZone("Australia/Melbourne");
    expect(formatDisplayDate("2026-08-02")).toBe("02 Aug 2026");
  });

  it("returns today's date in the default zone", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-02T14:30:00Z"));
    setDisplayTimeZone("Australia/Melbourne");
    expect(getTodayIsoDate()).toBe("2026-08-03");
    expect(getTodayIsoDate("UTC")).toBe("2026-08-02");
  });

  it("converts local dates to UTC in the default zone", () => {
    setDisplayTimeZone("Australia/Melbourne");
    expect(toUtcNaiveDateTime("2026-08-02")).toBe("2026-08-02T13:59:59");
  });

  it("uses UTC and warns once when no zone is set", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    expect(formatDisplayTime("2026-08-02T14:30:00Z")).toBe("02:30 pm");
    expect(formatDisplayDate("2026-08-02T14:30:00Z")).toBe("02 Aug 2026");
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("reads back the zone through getDisplayTimeZone", () => {
    setDisplayTimeZone("Australia/Perth");
    expect(getDisplayTimeZone()).toBe("Australia/Perth");
  });
});

describe("fixed month names", () => {
  afterEach(() => {
    setDisplayTimeZone(null);
    vi.restoreAllMocks();
  });

  it("writes September as Sep (short) and September (long)", () => {
    expect(formatDisplayDate("2026-09-01")).toBe("01 Sep 2026");
    expect(formatDisplayDateLong("2026-09-01")).toBe("1 September 2026");
    expect(formatDisplayDateTime("2026-09-01T14:14:00Z", "UTC")).toBe(
      "01 Sep 2026, 02:14 pm",
    );
  });

  it("shows midnight as 12:00 am and noon as 12:00 pm", () => {
    expect(formatDisplayTime("2026-08-02T00:00:00Z", "UTC")).toBe("12:00 am");
    expect(formatDisplayTime("2026-08-02T12:00:00Z", "UTC")).toBe("12:00 pm");
    expect(formatDisplayDateTime("2026-08-02T00:05:00Z", "UTC")).toBe(
      "02 Aug 2026, 12:05 am",
    );
  });

  it("covers every month with the table names", () => {
    const short = [
      "Jan",
      "Feb",
      "Mar",
      "Apr",
      "May",
      "Jun",
      "Jul",
      "Aug",
      "Sep",
      "Oct",
      "Nov",
      "Dec",
    ];
    short.forEach((name, index) => {
      const month = String(index + 1).padStart(2, "0");
      expect(formatDisplayDate(`2026-${month}-09`)).toBe(`09 ${name} 2026`);
    });
  });

  it("never asks ICU for month names", () => {
    const real = Intl.DateTimeFormat;
    const requested: Array<string | undefined> = [];
    vi.spyOn(Intl, "DateTimeFormat").mockImplementation(function (
      locale?: string | string[],
      options?: Intl.DateTimeFormatOptions,
    ) {
      requested.push(options?.month);
      return new real(locale, options);
    } as unknown as typeof Intl.DateTimeFormat);
    expect(formatDisplayDate("2026-09-01")).toBe("01 Sep 2026");
    expect(formatDisplayDateLong("2026-09-01")).toBe("1 September 2026");
    expect(formatDisplayDateTime("2026-09-01T14:14:00Z", "UTC")).toBe(
      "01 Sep 2026, 02:14 pm",
    );
    expect(requested.length).toBeGreaterThan(0);
    expect(requested.every((month) => month === "2-digit")).toBe(true);
  });
});
