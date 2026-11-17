import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ImportAction } from "@/lib/attendance-intake-api";
import { RecentActions } from "./recent-actions";

let perms = new Set([
  "attendance_import.read",
  "attendance_import.match",
  "attendance_import.delete",
  "attendance_import.bulk",
]);
let actions: ImportAction[] = [];
const undoMutate = vi.fn();

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useImportActions: () => ({ data: actions, isLoading: false }),
  useUndoImportAction: () => ({ mutate: undoMutate, isPending: false }),
}));

afterEach(() => {
  cleanup();
  undoMutate.mockReset();
  actions = [];
  perms = new Set([
    "attendance_import.read",
    "attendance_import.match",
    "attendance_import.delete",
    "attendance_import.bulk",
  ]);
});

function action(
  id: string,
  kind: string,
  counts: Record<string, number>,
  extra: Partial<ImportAction> = {},
): ImportAction {
  return {
    id,
    kind,
    counts,
    actor_user_id: "u-1",
    centre_id: "c-1",
    created_at: "2026-11-17T01:00:00",
    reason: null,
    row_count: 1,
    target_id: null,
    target_name: null,
    undo_of_action_id: null,
    undone_at: null,
    undone_by: null,
    ...extra,
  };
}

async function openPanel() {
  await userEvent.click(screen.getByRole("button", { name: "Recent actions" }));
  return screen.getByRole("list", { name: "Recent actions" });
}

describe("RecentActions", () => {
  it("lists the user's actions in words, with Undo for those not undone", async () => {
    actions = [
      action(
        "a-3",
        "UNDO_ACTION",
        { restored: 4 },
        { undo_of_action_id: "a-2" },
      ),
      action(
        "a-2",
        "BULK_DELETE",
        { deleted: 4 },
        { reason: "CONTRACTOR", undone_at: "2026-11-17T02:00:00" },
      ),
      action(
        "a-1",
        "BULK_ASSIGN",
        { matched: 40, already_recorded: 2 },
        { target_id: "s-1", target_name: "Rajesh Kumar" },
      ),
    ];
    render(<RecentActions centreId="c-1" />);
    const list = await openPanel();
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent(
      "4 check-ins are back in the queue to review.",
    );
    expect(within(items[0]).queryByRole("button", { name: "Undo" })).toBeNull();
    expect(items[1]).toHaveTextContent(
      "Deleted 4 check-ins. Reason: Contractor.",
    );
    expect(items[1]).toHaveTextContent("Undone");
    expect(within(items[1]).queryByRole("button", { name: "Undo" })).toBeNull();
    expect(items[2]).toHaveTextContent(
      "Matched 40 check-ins to Rajesh Kumar. 2 were already in SIMS, so nothing was added for them.",
    );
    await userEvent.click(
      within(items[2]).getByRole("button", { name: "Undo" }),
    );
    expect(undoMutate.mock.calls[0][0]).toEqual({
      centreId: "c-1",
      actionId: "a-1",
    });
  });

  it("drops Undo once an action has nothing left to undo", async () => {
    actions = [
      action(
        "a-1",
        "MATCH_PERSON",
        { matched: 2 },
        { target_name: "Asha Singh" },
      ),
    ];
    undoMutate.mockImplementation((_body, options) =>
      options.onSuccess({
        action_id: null,
        undone: 0,
        skipped: [
          { record_id: "r-1", reason: "wrong_state" },
          { record_id: "r-2", reason: "wrong_state" },
        ],
      }),
    );
    render(<RecentActions centreId="c-1" />);
    const list = await openPanel();
    await userEvent.click(within(list).getByRole("button", { name: "Undo" }));
    expect(within(list).queryByRole("button", { name: "Undo" })).toBeNull();
    expect(list).toHaveTextContent(
      "2 check-ins were not changed because they were already matched, deleted or undone. The screen now shows the latest version.",
    );
  });

  it("hides Undo when the user lacks the permission the server asks for", async () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    actions = [action("a-1", "BULK_TAG", { tagged: 3 })];
    render(<RecentActions centreId="c-1" />);
    const list = await openPanel();
    expect(within(list).queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("says when there is nothing yet", async () => {
    render(<RecentActions centreId="c-1" />);
    await userEvent.click(
      screen.getByRole("button", { name: "Recent actions" }),
    );
    expect(screen.getByText("No recent actions.")).toBeInTheDocument();
  });
});
