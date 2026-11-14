import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MinePanel } from "./review-mine";

const base = {
  card_id: "C-1",
  centre_name: "Centre",
  business_day: "2026-11-01",
  start_time: "09:00:00",
  end_time: "11:00:00",
  days_back: 13,
  back_dated: true,
  over_daily_cap: false,
  possible_duplicate: false,
  limit_days: 10,
  reason: "Forgot",
  row_version: 1,
  decided_by_name: "Priya Approver",
};
const items = [
  {
    ...base,
    id: "a",
    sevadar_name: "Shared Person",
    status: "REJECTED",
    decision_note: "Wrong day entered",
    decision_note_shared: true,
  },
  {
    ...base,
    id: "b",
    sevadar_name: "Rejected Silent",
    status: "REJECTED",
    decision_note: null,
    decision_note_shared: false,
  },
  {
    ...base,
    id: "c",
    sevadar_name: "Approved Silent",
    status: "APPROVED",
    decision_note: null,
    decision_note_shared: false,
  },
];

vi.mock("@/lib/attendance-review-api", () => ({
  REVIEW_PAGE_SIZE: 50,
  useReviewEntries: () => ({
    data: { items, total: 3 },
    isLoading: false,
    isError: false,
  }),
}));

afterEach(cleanup);

const ASK = "Ask an approver if you need the reason.";

describe("Sent by me table", () => {
  it("scrolls sideways inside a scroll cue", () => {
    render(<MinePanel centreId={null} />);
    const table = screen.getByRole("table");
    expect(table.closest(".scroll-cue__viewport")).not.toBeNull();
  });
});

describe("Sent by me decision column", () => {
  it("shows a shared comment under the approver's name", () => {
    render(<MinePanel centreId={null} />);
    const row = screen.getByRole("row", { name: "Shared Person" });
    expect(within(row).getByText("Priya Approver")).toBeVisible();
    expect(within(row).getByText("Wrong day entered")).toBeVisible();
    expect(within(row).queryByText(ASK)).toBeNull();
  });

  it("tells the sender to ask when a rejection has no shared comment", () => {
    render(<MinePanel centreId={null} />);
    const row = screen.getByRole("row", { name: "Rejected Silent" });
    expect(within(row).getByText(ASK)).toBeVisible();
  });

  it("shows only the name for an approval with no comment", () => {
    render(<MinePanel centreId={null} />);
    const row = screen.getByRole("row", { name: "Approved Silent" });
    expect(within(row).getByText("Priya Approver")).toBeVisible();
    expect(within(row).queryByText(ASK)).toBeNull();
  });
});
