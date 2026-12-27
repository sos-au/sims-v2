import { describe, expect, it } from "vitest";

import {
  attendanceMethodBadge,
  attendanceSessionText,
  visibleSevaArea,
} from "./attendance-labels";

const MEL = "Australia/Melbourne";

describe("attendanceSessionText", () => {
  it("shows check-in, check-out and duration on the same local day", () => {
    expect(
      attendanceSessionText(
        "2026-09-11T22:04:00Z",
        "2026-09-12T03:32:00Z",
        "5h 28m",
        MEL,
      ),
    ).toBe("Check-in 08:04 am · Check-out 01:32 pm · 5h 28m");
  });

  it("omits the duration when none is given", () => {
    expect(
      attendanceSessionText(
        "2026-09-11T22:04:00Z",
        "2026-09-12T03:32:00Z",
        null,
        MEL,
      ),
    ).toBe("Check-in 08:04 am · Check-out 01:32 pm");
  });

  it("says Not checked out when there is no end", () => {
    expect(attendanceSessionText("2026-09-11T22:04:00Z", null, "5h", MEL)).toBe(
      "Check-in 08:04 am · Not checked out",
    );
  });

  it("says Not checked out when the end is on a later local day", () => {
    expect(
      attendanceSessionText(
        "2026-09-12T11:00:00Z",
        "2026-09-12T15:00:00Z",
        "4h",
        MEL,
      ),
    ).toBe("Check-in 09:00 pm · Not checked out");
  });

  it("judges the day in the zone, not in UTC", () => {
    expect(
      attendanceSessionText(
        "2026-09-12T12:30:00Z",
        "2026-09-12T14:30:00Z",
        "2h",
        MEL,
      ),
    ).toContain("Not checked out");
  });

  it("says Not checked out when the end equals the start", () => {
    expect(
      attendanceSessionText(
        "2026-09-12T01:00:00Z",
        "2026-09-12T01:00:00Z",
        null,
        MEL,
      ),
    ).toContain("Not checked out");
  });
});

describe("visibleSevaArea", () => {
  it("keeps a real seva area", () => {
    expect(visibleSevaArea("Kitchen")).toBe("Kitchen");
  });

  it("hides Attendance Register in any case", () => {
    expect(visibleSevaArea(" Attendance Register ")).toBeNull();
    expect(visibleSevaArea("ATTENDANCE REGISTER")).toBeNull();
  });

  it("hides blank names", () => {
    expect(visibleSevaArea("")).toBeNull();
    expect(visibleSevaArea(null)).toBeNull();
  });
});

describe("attendanceMethodBadge", () => {
  it("names how each row was recorded in the owner's words", () => {
    expect(attendanceMethodBadge("CARD_SCAN")).toEqual({
      kind: "ok",
      label: "ID Card/QR Code",
    });
    expect(attendanceMethodBadge("MANUAL_ENTRY")).toEqual({
      kind: "indigo",
      label: "Manual attendance",
    });
    expect(attendanceMethodBadge("IMPORT")).toEqual({
      kind: "gray",
      label: "CSV import",
    });
    expect(attendanceMethodBadge("LEGACY_INITIAL")).toEqual({
      kind: "gray",
      label: "Legacy - initial migration",
    });
  });
});
