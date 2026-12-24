import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setDisplayTimeZone } from "@/lib/utils";
import { centreClock, slotLabel } from "./todays-count-format";

describe("today's count times", () => {
  // The browser zone must not move the centre's wall clock.
  beforeEach(() => setDisplayTimeZone("Australia/Perth"));
  afterEach(() => setDisplayTimeZone(null));

  it("reads the centre's own clock from the offset time", () => {
    expect(centreClock("2026-12-24T10:30:00+11:00")).toBe("10:30 am");
    expect(centreClock("2026-12-24T16:05:00+11:00")).toBe("04:05 pm");
    expect(centreClock("2026-12-24T00:00:00+11:00")).toBe("12:00 am");
  });

  it("gives a dash for a value that is not a time", () => {
    expect(centreClock("")).toBe("—");
    expect(centreClock("not a time")).toBe("—");
  });

  it("joins the slot start and end", () => {
    expect(
      slotLabel({
        slot_start: "2026-12-24T09:30:00+11:00",
        slot_end: "2026-12-24T10:00:00+11:00",
        slot_start_zone: null,
        slot_end_zone: null,
      }),
    ).toBe("09:30 am–10:00 am");
  });

  // The day clocks go back, 02:00 to 03:00 happens twice.
  it.each([
    [
      "01:30:00+11:00",
      "02:00:00+11:00",
      null,
      "AEDT",
      "01:30 am–02:00 am AEDT",
    ],
    [
      "02:00:00+11:00",
      "02:30:00+11:00",
      "AEDT",
      "AEDT",
      "02:00 am–02:30 am AEDT",
    ],
    [
      "02:30:00+11:00",
      "02:00:00+10:00",
      "AEDT",
      "AEST",
      "02:30 am AEDT–02:00 am AEST",
    ],
    [
      "02:00:00+10:00",
      "02:30:00+10:00",
      "AEST",
      "AEST",
      "02:00 am–02:30 am AEST",
    ],
    [
      "02:30:00+10:00",
      "03:00:00+10:00",
      "AEST",
      null,
      "02:30 am AEST–03:00 am",
    ],
  ])(
    "names the zone on a time that happens twice (%s to %s)",
    (start, end, startZone, endZone, label) => {
      expect(
        slotLabel({
          slot_start: `2026-04-05T${start}`,
          slot_end: `2026-04-05T${end}`,
          slot_start_zone: startZone,
          slot_end_zone: endZone,
        }),
      ).toBe(label);
    },
  );
});
