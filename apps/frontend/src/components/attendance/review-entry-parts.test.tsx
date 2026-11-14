import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { AttendanceReviewEntryRead } from "@/lib/api-types";
import { setDisplayTimeZone } from "@/lib/utils";
import { WhenCell } from "./review-entry-parts";

function entry(end: string | null) {
  return {
    business_day: "2026-11-02",
    start_time: "2026-11-01T22:00:00Z",
    end_time: end,
    days_back: 3,
  } as AttendanceReviewEntryRead;
}

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));

afterEach(() => {
  cleanup();
  setDisplayTimeZone(null);
});

describe("WhenCell", () => {
  it("keeps each check-in and check-out part on one line", () => {
    render(<WhenCell entry={entry("2026-11-02T01:00:00Z")} />);

    for (const part of ["Check-in 09:00 am", "Check-out 12:00 pm"]) {
      expect(screen.getByText(part)).toHaveClass("whitespace-nowrap");
    }
    expect(
      screen.getByText("Check-in 09:00 am").parentElement,
    ).toHaveTextContent(/^Check-in 09:00 am · Check-out 12:00 pm$/);
  });

  it("keeps the open-session parts on one line each", () => {
    render(<WhenCell entry={entry(null)} />);

    expect(screen.getByText("Check-in 09:00 am")).toHaveClass(
      "whitespace-nowrap",
    );
    expect(screen.getByText("Not checked out")).toHaveClass(
      "whitespace-nowrap",
    );
  });
});
