import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ImportSummary } from "@/lib/attendance-intake-api";
import { CountsStrip } from "./counts-strip";

afterEach(cleanup);

const summary: ImportSummary = {
  centre_name: "Example Centre",
  review_people: 800,
  review_rows: 3000,
  contractor_people: 12,
  contractor_rows: 7900,
  matched_rows: 12400,
  already_recorded_rows: 1200,
  deleted_rows: 100,
  invalid_rows: 12,
  bulk_people: 0,
  bulk_rows: 0,
  truncated: false,
  total_rows: 16865,
  batch_count: 3,
  people: 5900,
  matched_profiles: 1050,
};

const ONE: ImportSummary = {
  ...summary,
  review_people: 1,
  review_rows: 1,
  contractor_rows: 1,
  matched_rows: 1,
  already_recorded_rows: 1,
  deleted_rows: 1,
  invalid_rows: 1,
  total_rows: 1,
  batch_count: 1,
  people: 1,
  matched_profiles: 1,
};

// Likely contractors are not on screen.
const HIDDEN = { contractorsShown: false, onHideContractors: vi.fn() };

function button(name: string) {
  return screen.getByRole("button", { name });
}

describe("CountsStrip", () => {
  it("shows the owner's summary wording", () => {
    render(<CountsStrip {...HIDDEN} summary={summary} onOpenTable={vi.fn()} />);
    for (const text of [
      "Check-ins: 16,865 from 3 files",
      "People: 5,900 (by name and mobile as typed)",
      "Matched: 12,400 check-ins, to 1,050 SIMS profiles",
      "To review: 3,000 check-ins (800 people)",
      "Already in SIMS: 1,200 check-ins (not added again)",
      "Likely contractor: 7,900 check-ins (hidden)",
      "Deleted: 100",
      "Can't be read: 12",
    ]) {
      expect(button(text)).toBeInTheDocument();
    }
    expect(button("Show")).toBeInTheDocument();
    expect(
      button("Likely contractor: 7,900 check-ins (hidden)").parentElement,
    ).toHaveTextContent("Likely contractor: 7,900 check-ins (hidden)·Show");
  });

  it("uses the singular for one", () => {
    render(<CountsStrip {...HIDDEN} summary={ONE} onOpenTable={vi.fn()} />);
    for (const text of [
      "Check-ins: 1 from 1 file",
      "People: 1 (by name and mobile as typed)",
      "Matched: 1 check-in, to 1 SIMS profile",
      "To review: 1 check-in (1 person)",
      "Already in SIMS: 1 check-in (not added again)",
      "Likely contractor: 1 check-in (hidden)",
      "Deleted: 1",
      "Can't be read: 1",
    ]) {
      expect(button(text)).toBeInTheDocument();
    }
  });

  it("opens the people table filtered to each count", async () => {
    const onOpenTable = vi.fn();
    render(
      <CountsStrip {...HIDDEN} summary={summary} onOpenTable={onOpenTable} />,
    );
    const expected: Array<[string, object]> = [
      [
        "Check-ins: 16,865 from 3 files",
        { status: null, likely_contractor: "all" },
      ],
      [
        "People: 5,900 (by name and mobile as typed)",
        { status: null, likely_contractor: "all" },
      ],
      [
        "Matched: 12,400 check-ins, to 1,050 SIMS profiles",
        { status: "matched", likely_contractor: "all" },
      ],
      [
        "To review: 3,000 check-ins (800 people)",
        { status: "review", likely_contractor: "hide" },
      ],
      [
        "Already in SIMS: 1,200 check-ins (not added again)",
        { status: "already", likely_contractor: "all" },
      ],
      [
        "Likely contractor: 7,900 check-ins (hidden)",
        { status: "review", likely_contractor: "only" },
      ],
      ["Deleted: 100", { status: "deleted", likely_contractor: "all" }],
      ["Can't be read: 12", { status: "invalid", likely_contractor: "all" }],
    ];
    for (const [name, filter] of expected) {
      onOpenTable.mockClear();
      await userEvent.click(button(name));
      expect(onOpenTable).toHaveBeenCalledWith(filter);
    }
  });

  it("Show opens the contractor view for operators", async () => {
    const onOpenTable = vi.fn();
    const onShow = vi.fn();
    render(
      <CountsStrip
        {...HIDDEN}
        summary={summary}
        onOpenTable={onOpenTable}
        onShowContractors={onShow}
      />,
    );
    await userEvent.click(button("Show"));
    expect(onShow).toHaveBeenCalledTimes(1);
    expect(onOpenTable).not.toHaveBeenCalled();
  });

  it("Show opens the table of likely contractors for read-only users", async () => {
    const onOpenTable = vi.fn();
    render(
      <CountsStrip {...HIDDEN} summary={summary} onOpenTable={onOpenTable} />,
    );
    await userEvent.click(button("Show"));
    expect(onOpenTable).toHaveBeenCalledWith({
      status: "review",
      likely_contractor: "only",
    });
  });

  it("reads (shown) and Hide while likely contractors show", async () => {
    const onOpenTable = vi.fn();
    const onShow = vi.fn();
    const onHide = vi.fn();
    render(
      <CountsStrip
        summary={summary}
        onOpenTable={onOpenTable}
        onShowContractors={onShow}
        contractorsShown
        onHideContractors={onHide}
      />,
    );
    expect(
      button("Likely contractor: 7,900 check-ins (shown)").parentElement,
    ).toHaveTextContent("Likely contractor: 7,900 check-ins (shown)·Hide");
    expect(screen.queryByRole("button", { name: "Show" })).toBeNull();
    await userEvent.click(button("Hide"));
    expect(onHide).toHaveBeenCalledTimes(1);
    expect(onShow).not.toHaveBeenCalled();
    expect(onOpenTable).not.toHaveBeenCalled();
  });
});
