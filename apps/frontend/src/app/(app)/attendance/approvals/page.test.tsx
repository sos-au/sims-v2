import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AttendanceReviewEntryRead } from "@/lib/api-types";
import ApprovalsPage from "./page";

let permissions: string[] = [];
const centreArgs: (string | null)[] = [];
const listResult = vi.fn();
const approve = vi.fn();
const reject = vi.fn();
const bulk = vi.fn();

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centreId: "centre-1" }),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    can: (p: string) => permissions.includes(p),
    isLoading: false,
  }),
}));
vi.mock("@/lib/attendance-review-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/attendance-review-api")>()),
  useReviewEntries: (view: string, centre: string | null, offset: number) => {
    centreArgs.push(centre);
    return listResult(view, offset);
  },
  useDecideReviewEntry: (kind: string) => ({
    mutate: kind === "approve" ? approve : reject,
    isPending: false,
  }),
  useBulkApproveReviewEntries: () => ({ mutate: bulk, isPending: false }),
}));

function entry(
  over: Partial<AttendanceReviewEntryRead> = {},
): AttendanceReviewEntryRead {
  return {
    id: "e1",
    row_version: 3,
    status: "PENDING",
    route: "MANUAL",
    centre_id: "centre-1",
    centre_name: "Melbourne",
    sevadar_id: "s1",
    sevadar_name: "Asha Singh",
    card_id: "SVD-MEL-000001",
    business_day: "2026-08-02",
    start_time: "2026-08-02T09:00:00",
    end_time: "2026-08-02T12:00:00",
    back_dated: true,
    over_daily_cap: false,
    days_back: 14,
    limit_days: 10,
    daily_cap: 10,
    daily_count: 2,
    reason: "Forgot to sign in",
    requested_by_name: "Ravi Kumar",
    requested_at: "2026-08-16T01:00:00Z",
    possible_duplicate: false,
    ...over,
  } as AttendanceReviewEntryRead;
}

function page(items: AttendanceReviewEntryRead[], total = items.length) {
  return { data: { items, total }, isLoading: false, isError: false };
}

beforeEach(() => {
  permissions = ["attendance.approve", "attendance.manual"];
  listResult.mockImplementation((view: string) =>
    view === "waiting"
      ? page([
          entry(),
          entry({
            id: "e2",
            sevadar_name: "Bina Kaur",
            back_dated: false,
            over_daily_cap: true,
            possible_duplicate: true,
            days_back: 1,
          }),
        ])
      : page([
          entry({
            id: "m1",
            status: "REJECTED",
            decided_by_name: "Dev Patel",
            decision_note: "Wrong sevadar",
            decision_note_shared: true,
          }),
        ]),
  );
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  centreArgs.length = 0;
});

describe("approvals page: Waiting tab", () => {
  it("lists every centre the person can act on, whatever centre is selected", async () => {
    render(<ApprovalsPage />);
    await userEvent
      .setup()
      .click(screen.getByRole("tab", { name: "Sent by me" }));
    expect(centreArgs.length).toBeGreaterThan(0);
    expect(centreArgs.every((centre) => centre === null)).toBe(true);
  });

  it("lists each field an approver needs", () => {
    render(<ApprovalsPage />);
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    expect(row).toHaveTextContent("SVD-MEL-000001");
    expect(row).toHaveTextContent("Melbourne");
    expect(row).toHaveTextContent("02 Aug 2026");
    expect(row).toHaveTextContent("More than 10 days old");
    expect(row).toHaveTextContent("14 days back");
    expect(row).toHaveTextContent("Ravi Kumar");
    expect(row).toHaveTextContent("Forgot to sign in");
    expect(row).not.toHaveTextContent("Possible duplicate");
    const second = screen.getByRole("row", { name: /Bina Kaur/ });
    expect(second).toHaveTextContent("Over the daily limit");
    expect(second).toHaveTextContent("Possible duplicate");
    expect(second).toHaveTextContent("1 day back");
  });

  it("approves one entry with its row version", async () => {
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    await user.click(within(row).getByRole("button", { name: /^Approve/ }));
    await user.click(screen.getByRole("button", { name: "Confirm approve" }));
    expect(approve).toHaveBeenCalledWith(
      { id: "e1", row_version: 3 },
      expect.any(Object),
    );
  });

  it("needs a note of 5 or more characters to reject", async () => {
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    await user.click(within(row).getByRole("button", { name: /^Reject/ }));
    const send = screen.getByRole("button", { name: "Confirm reject" });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("Reason for rejecting"), "abc");
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("Reason for rejecting"), "def");
    expect(send).toBeEnabled();
    await user.click(send);
    expect(reject).toHaveBeenCalledWith(
      { id: "e1", row_version: 3, note: "abcdef", share_note: false },
      expect.any(Object),
    );
  });

  it("shows the already-decided message from a 409", async () => {
    const message =
      "Approve cannot be completed because this entry was already approved by Dev Patel on 02 Aug 2026. Refresh the list to see entries still waiting.";
    approve.mockImplementation((_b, o) =>
      o.onError({ response: { status: 409, data: { detail: message } } }),
    );
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    await user.click(within(row).getByRole("button", { name: /^Approve/ }));
    await user.click(screen.getByRole("button", { name: "Confirm approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("approves selected entries and shows each result", async () => {
    bulk.mockImplementation((_items, o) =>
      o.onSuccess([
        { id: "e1", ok: true, message: null },
        { id: "e2", ok: false, message: "Sevadar is inactive." },
      ]),
    );
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    const all = screen.getByRole("button", { name: /^Approve selected/ });
    expect(all).toBeDisabled();
    await user.click(
      screen.getByRole("checkbox", { name: "Select Asha Singh" }),
    );
    await user.click(
      screen.getByRole("checkbox", { name: "Select Bina Kaur" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Approve selected (2)" }),
    );
    expect(bulk).toHaveBeenCalledWith(
      [
        { id: "e1", row_version: 3 },
        { id: "e2", row_version: 3 },
      ],
      expect.any(Object),
    );
    const results = await screen.findByRole("region", {
      name: "Approve selected results",
    });
    expect(results).toHaveTextContent("Asha Singh");
    expect(results).toHaveTextContent("Approved");
    expect(results).toHaveTextContent("Not approved");
    expect(results).toHaveTextContent("Sevadar is inactive.");
  });

  // 50 clicks each re-render a 51-row table; under parallel coverage runs
  // this nears the 5 s default.
  it("stops selecting at 50 entries", async () => {
    const many = Array.from({ length: 51 }, (_, i) =>
      entry({ id: `x${i}`, sevadar_name: `Person ${i}` }),
    );
    listResult.mockImplementation((view: string) =>
      view === "waiting" ? page(many, 51) : page([]),
    );
    render(<ApprovalsPage />);
    const boxes = screen.getAllByRole("checkbox", { name: /^Select Person/ });
    for (const box of boxes.slice(0, 50)) fireEvent.click(box);
    expect(boxes[50]).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Approve selected (50)" }),
    ).toBeEnabled();
  }, 15_000);

  it("pages through the waiting list", async () => {
    listResult.mockImplementation((view: string, offset: number) =>
      view === "waiting"
        ? page([entry()], 120)
        : page([offset ? entry() : entry()]),
    );
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    expect(screen.getByText("Showing 1 to 50 of 120")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(listResult).toHaveBeenCalledWith("waiting", 50);
  });
});

describe("approvals page: selection, paging and tabs", () => {
  it("drops a decided entry from the selection", async () => {
    const three = ["e1", "e2", "e3"].map((id, i) =>
      entry({ id, sevadar_name: `Person ${i + 1}` }),
    );
    let items = three;
    listResult.mockImplementation((view: string) =>
      view === "waiting" ? page(items) : page([]),
    );
    const user = userEvent.setup();
    const { rerender } = render(<ApprovalsPage />);
    for (const n of [1, 2, 3]) {
      await user.click(
        screen.getByRole("checkbox", { name: `Select Person ${n}` }),
      );
    }
    expect(
      screen.getByRole("button", { name: "Approve selected (3)" }),
    ).toBeVisible();
    items = three.slice(1);
    rerender(<ApprovalsPage />);
    expect(
      screen.getByRole("button", { name: "Approve selected (2)" }),
    ).toBeVisible();
  });

  it("clears the selection on a page change", async () => {
    listResult.mockImplementation((view: string) =>
      view === "waiting" ? page([entry()], 120) : page([]),
    );
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    await user.click(
      screen.getByRole("checkbox", { name: "Select Asha Singh" }),
    );
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(
      screen.getByRole("button", { name: "Approve selected" }),
    ).toBeDisabled();
  });

  it("steps back a page when the last row of a page is decided", async () => {
    listResult.mockImplementation((view: string, offset: number) =>
      view === "waiting"
        ? offset === 0
          ? page([entry()], 51)
          : page([], 50)
        : page([]),
    );
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByRole("row", { name: /Asha Singh/ })).toBeVisible();
    expect(screen.queryByText("Nothing is waiting for approval.")).toBeNull();
  });

  it("moves between tabs with the arrow keys", async () => {
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    const waiting = screen.getByRole("tab", { name: "Waiting" });
    const mine = screen.getByRole("tab", { name: "Sent by me" });
    expect(waiting).toHaveAttribute("tabindex", "0");
    expect(mine).toHaveAttribute("tabindex", "-1");
    waiting.focus();
    await user.keyboard("{ArrowRight}");
    expect(mine).toHaveFocus();
    expect(mine).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowRight}");
    expect(waiting).toHaveFocus();
    await user.keyboard("{End}");
    expect(mine).toHaveFocus();
    await user.keyboard("{Home}");
    expect(waiting).toHaveFocus();
  });
});

describe("approvals page: bulk results, dates and limits", () => {
  it("keeps sevadar names in the results after the list refreshes", async () => {
    bulk.mockImplementation((_items, o) =>
      o.onSuccess([
        { id: "e1", ok: true, message: null },
        { id: "e2", ok: true, message: null },
      ]),
    );
    const two = [entry(), entry({ id: "e2", sevadar_name: "Bina Kaur" })];
    let items = two;
    listResult.mockImplementation((view: string) =>
      view === "waiting" ? page(items) : page([]),
    );
    const user = userEvent.setup();
    const { rerender } = render(<ApprovalsPage />);
    await user.click(
      screen.getByRole("checkbox", { name: "Select Asha Singh" }),
    );
    await user.click(
      screen.getByRole("checkbox", { name: "Select Bina Kaur" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Approve selected (2)" }),
    );
    items = [];
    rerender(<ApprovalsPage />);
    const results = screen.getByRole("region", {
      name: "Approve selected results",
    });
    expect(results).toHaveTextContent("Asha Singh");
    expect(results).toHaveTextContent("Bina Kaur");
    expect(results).not.toHaveTextContent("Unnamed sevadar");
  });

  it("shows when the entry was submitted", () => {
    render(<ApprovalsPage />);
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    expect(row).toHaveTextContent("Ravi Kumar");
    expect(row).toHaveTextContent("16 Aug 2026");
  });

  it.each([
    [0, "Before today"],
    [1, "More than 1 day old"],
    [10, "More than 10 days old"],
  ])("words the limit %j as %j", (limit, text) => {
    listResult.mockImplementation(() => page([entry({ limit_days: limit })]));
    render(<ApprovalsPage />);
    expect(screen.getByRole("row", { name: /Asha Singh/ })).toHaveTextContent(
      text,
    );
  });
});

describe("approvals page: Waiting tab fallback", () => {
  it("says Back-dated when the limit is not given", () => {
    listResult.mockImplementation(() =>
      page([entry({ limit_days: null, daily_cap: null, daily_count: null })]),
    );
    render(<ApprovalsPage />);
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    expect(row).toHaveTextContent("Back-dated");
    expect(row).not.toHaveTextContent("More than");
  });
});

describe("approvals page: Sent by me tab", () => {
  it("is read-only and shows status and note", async () => {
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    await user.click(screen.getByRole("tab", { name: "Sent by me" }));
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    expect(row).toHaveTextContent("Rejected");
    expect(row).toHaveTextContent("Dev Patel");
    expect(row).toHaveTextContent("Wrong sevadar");
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("does not explain the limits to the submitter", async () => {
    listResult.mockImplementation((view: string) =>
      view === "mine"
        ? page([
            entry({
              id: "m2",
              limit_days: null,
              daily_cap: null,
              daily_count: null,
            }),
          ])
        : page([]),
    );
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    await user.click(screen.getByRole("tab", { name: "Sent by me" }));
    expect(
      screen.queryByRole("columnheader", { name: "Why it needs approval" }),
    ).toBeNull();
    const row = screen.getByRole("row", { name: /Asha Singh/ });
    expect(row).not.toHaveTextContent(/more than|daily limit|Back-dated/i);
  });

  it("is the only tab without attendance.approve", () => {
    permissions = ["attendance.manual"];
    render(<ApprovalsPage />);
    expect(screen.queryByRole("tab", { name: "Waiting" })).toBeNull();
    expect(screen.getByRole("tab", { name: "Sent by me" })).toBeVisible();
    expect(listResult).not.toHaveBeenCalledWith("waiting", 0);
  });
});

describe("approvals page: pinned decision column", () => {
  it("pins the Decision header and cells, with both buttons in each row", () => {
    render(<ApprovalsPage />);
    expect(screen.getByRole("table")).toHaveClass("waiting-tbl");
    const header = screen.getByRole("columnheader", { name: "Decision" });
    expect(header).toHaveClass("waiting-decision");
    for (const name of [/Asha Singh/, /Bina Kaur/]) {
      const row = screen.getByRole("row", { name });
      const cells = within(row).getAllByRole("cell");
      const decision = cells[cells.length - 1];
      expect(decision).toHaveClass("waiting-decision");
      expect(
        within(decision).getByRole("button", { name: /^Approve/ }),
      ).toBeTruthy();
      expect(
        within(decision).getByRole("button", { name: /^Reject/ }),
      ).toBeTruthy();
    }
  });

  it("leaves the Sent by me table as a plain table", async () => {
    const user = userEvent.setup();
    render(<ApprovalsPage />);
    await user.click(screen.getByRole("tab", { name: "Sent by me" }));
    expect(screen.getByRole("table")).not.toHaveClass("waiting-tbl");
    expect(document.querySelector(".waiting-decision")).toBeNull();
    expect(document.querySelector(".tbl-stack")).toBeNull();
  });
});
