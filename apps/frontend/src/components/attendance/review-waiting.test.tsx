import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WaitingPanel } from "./review-waiting";

const approveMutate = vi.fn();
const rejectMutate = vi.fn();

function entry(id: string, name: string, rowVersion: number) {
  return {
    id,
    sevadar_name: name,
    card_id: "C-1",
    centre_name: "Centre",
    business_day: "2026-11-01",
    start_time: "2026-11-01T09:00:00",
    end_time: rowVersion === 5 ? "2026-11-02T01:00:00" : "2026-11-01T11:00:00",
    days_back: 13,
    back_dated: true,
    over_daily_cap: false,
    possible_duplicate: false,
    limit_days: 10,
    requested_by_name: "Sender",
    requested_at: "2026-11-14T01:00:00Z",
    reason: "Forgot to record",
    row_version: rowVersion,
    status: "PENDING",
  };
}

vi.mock("@/lib/attendance-review-api", () => ({
  REVIEW_PAGE_SIZE: 50,
  reviewErrorMessage: (_e: unknown, fallback: string) => fallback,
  useBulkApproveReviewEntries: () => ({ mutate: vi.fn(), isPending: false }),
  useDecideReviewEntry: (decision: "approve" | "reject") => ({
    mutate: decision === "approve" ? approveMutate : rejectMutate,
    isPending: false,
  }),
  useReviewEntries: () => ({
    data: {
      items: [entry("e1", "Asha Rao", 3), entry("e2", "Ben Lee", 5)],
      total: 2,
    },
    isLoading: false,
    isError: false,
  }),
}));

beforeEach(() => {
  approveMutate.mockReset();
  rejectMutate.mockReset();
});
afterEach(cleanup);

const SHARE = "Show this comment to the person who sent it";

describe("Waiting table", () => {
  it("scrolls sideways inside a scroll cue", () => {
    render(<WaitingPanel centreId={null} />);
    const table = screen.getByRole("table");
    expect(table.closest(".scroll-cue__viewport")).not.toBeNull();
  });
});

describe("Waiting decisions", () => {
  it("opens the approve form with an optional comment and an unticked box", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    expect(screen.getByLabelText("Comment (optional)")).toBeVisible();
    expect(screen.getByText("Optional. 5 to 500 characters.")).toBeVisible();
    expect(screen.getByLabelText(SHARE)).not.toBeChecked();
    expect(
      screen.getByRole("button", { name: "Confirm approve" }),
    ).toBeEnabled();
  });

  it("enables the share box only from 5 characters", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    const box = screen.getByLabelText(SHARE);
    expect(box).toBeDisabled();
    await user.type(screen.getByLabelText("Comment (optional)"), "Ok  ");
    expect(box).toBeDisabled();
    await user.type(screen.getByLabelText("Comment (optional)"), "fine");
    expect(box).toBeEnabled();
  });

  it("explains a 1 to 4 character approve comment without an alert", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    const line = "Write at least 5 characters, or clear the comment.";
    expect(screen.queryByText(line)).toBeNull();
    await user.type(screen.getByLabelText("Comment (optional)"), "Ok");
    expect(screen.getByText(line)).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByLabelText(SHARE)).toHaveAccessibleDescription(
      "Optional. 5 to 500 characters.",
    );
    await user.type(screen.getByLabelText("Comment (optional)"), "ayyy");
    expect(screen.queryByText(line)).toBeNull();
  });

  it("approves with no comment and sends only the row version", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    await user.click(screen.getByRole("button", { name: "Confirm approve" }));
    expect(approveMutate).toHaveBeenCalledTimes(1);
    const body = approveMutate.mock.calls[0][0];
    expect(body).toEqual({ id: "e1", row_version: 3 });
    expect("note" in body).toBe(false);
    expect("share_note" in body).toBe(false);
  });

  it("approves with a shared comment", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    await user.type(screen.getByLabelText("Comment (optional)"), "  Checked  ");
    await user.click(screen.getByLabelText(SHARE));
    await user.click(screen.getByRole("button", { name: "Confirm approve" }));
    expect(approveMutate.mock.calls[0][0]).toEqual({
      id: "e1",
      row_version: 3,
      note: "Checked",
      share_note: true,
    });
  });

  it("clears the share box when the comment drops under 5 characters", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    const comment = screen.getByLabelText("Comment (optional)");
    await user.type(comment, "Checked fine");
    await user.click(screen.getByLabelText(SHARE));
    expect(screen.getByLabelText(SHARE)).toBeChecked();
    await user.clear(comment);
    await user.type(comment, "Abc");
    await user.type(comment, "defghij");
    expect(screen.getByLabelText(SHARE)).toBeEnabled();
    expect(screen.getByLabelText(SHARE)).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Confirm approve" }));
    expect(approveMutate.mock.calls[0][0]).toEqual({
      id: "e1",
      row_version: 3,
      note: "Abcdefghij",
      share_note: false,
    });
  });

  it("needs 5 characters before Confirm reject is enabled", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Reject Ben Lee" }));
    expect(screen.getByLabelText("Reason for rejecting")).toBeVisible();
    expect(screen.getByText("Required. 5 to 500 characters.")).toBeVisible();
    const confirm = screen.getByRole("button", { name: "Confirm reject" });
    expect(confirm).toBeDisabled();
    await user.type(screen.getByLabelText("Reason for rejecting"), "Dupe");
    expect(confirm).toBeDisabled();
    await user.type(screen.getByLabelText("Reason for rejecting"), "s");
    expect(confirm).toBeEnabled();
    await user.click(confirm);
    expect(rejectMutate.mock.calls[0][0]).toEqual({
      id: "e2",
      row_version: 5,
      note: "Dupes",
      share_note: false,
    });
  });

  it("keeps one form open at a time", async () => {
    const user = userEvent.setup();
    render(<WaitingPanel centreId={null} />);
    await user.click(screen.getByRole("button", { name: "Approve Asha Rao" }));
    await user.click(screen.getByRole("button", { name: "Reject Ben Lee" }));
    expect(screen.getAllByRole("form")).toHaveLength(1);
    expect(screen.getByLabelText("Reason for rejecting")).toBeVisible();
    expect(screen.queryByLabelText("Comment (optional)")).toBeNull();
    const row = screen.getByRole("row", { name: "Asha Rao" });
    expect(
      within(row).getByRole("button", { name: "Approve Asha Rao" }),
    ).toBeVisible();
  });
});

describe("Waiting entry times", () => {
  it("shows plain check-in text with no bracketed date", () => {
    render(<WaitingPanel centreId={null} />);
    // Each part is its own no-wrap span, so match the cell's whole text.
    const sessionLine = (pattern: RegExp) =>
      screen.getByText(
        (_content, element) =>
          element?.tagName === "SPAN" &&
          element.classList.contains("faint") &&
          pattern.test(element.textContent ?? ""),
      );
    expect(
      sessionLine(/^Check-in \d\d:\d\d [ap]m · Check-out \d\d:\d\d [ap]m$/),
    ).toBeVisible();
    expect(
      sessionLine(/^Check-in \d\d:\d\d [ap]m · Not checked out$/),
    ).toBeVisible();
    for (const el of screen.getAllByText(/Check-in/)) {
      expect(el.textContent).not.toContain("(");
    }
  });
});
