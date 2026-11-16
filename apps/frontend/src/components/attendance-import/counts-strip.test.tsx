import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ImportSummary } from "@/lib/attendance-intake-api";
import { CountsStrip } from "./counts-strip";

afterEach(cleanup);

const summary: ImportSummary = {
  review_people: 3848,
  review_rows: 22800,
  contractor_people: 12,
  contractor_rows: 40,
  matched_rows: 1234,
  already_recorded_rows: 600,
  deleted_rows: 7,
  invalid_rows: 3,
  bulk_people: 0,
  bulk_rows: 0,
  truncated: false,
  total_rows: 24000,
  batch_count: 4,
  people: 4000,
  matched_profiles: 900,
};

function group(label: string) {
  return screen.getByText(label).closest("div")!;
}

describe("CountsStrip", () => {
  it("shows each count in words", () => {
    render(<CountsStrip summary={summary} />);
    expect(group("To review")).toHaveTextContent(
      "To review3,848 people22,800 check-ins",
    );
    expect(group("Matched")).toHaveTextContent("Matched1,234 check-ins");
    expect(group("Already in SIMS")).toHaveTextContent(
      "Already in SIMS600 check-ins",
    );
    expect(group("Deleted")).toHaveTextContent("Deleted7 check-ins");
    expect(group("Can't be read")).toHaveTextContent(
      "Can't be read3 check-ins",
    );
  });

  it("says how many likely contractors are hidden, with Show", async () => {
    const onShow = vi.fn();
    render(<CountsStrip summary={summary} onShowContractors={onShow} />);
    expect(
      screen.getByText("Likely contractor: 12 people (hidden)"),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(onShow).toHaveBeenCalledTimes(1);
  });

  it("offers Show only when the contractor view is available", () => {
    render(<CountsStrip summary={summary} />);
    expect(
      screen.getByText("Likely contractor: 12 people (hidden)"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show" })).toBeNull();
  });

  it("uses one person and one check-in in the singular", () => {
    render(
      <CountsStrip
        summary={{
          ...summary,
          review_people: 1,
          review_rows: 1,
          contractor_people: 1,
        }}
      />,
    );
    expect(group("To review")).toHaveTextContent("To review1 person1 check-in");
    expect(
      screen.getByText("Likely contractor: 1 person (hidden)"),
    ).toBeInTheDocument();
  });
});
