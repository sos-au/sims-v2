import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ImportAction } from "@/lib/attendance-intake-api";
import { LastActionBar } from "./last-action-bar";

const undoMutate = vi.fn();
let actions: ImportAction[] = [];
let perms = new Set([
  "attendance_import.match",
  "attendance_import.delete",
  "attendance_import.bulk",
]);

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useImportActions: () => ({ data: actions, isLoading: false }),
  useUndoImportAction: () => ({ mutate: undoMutate, isPending: false }),
}));

// The bar must not look sevadars up: readers may lack sevadar.read.
const { sevadarLookup } = vi.hoisted(() => ({ sevadarLookup: vi.fn() }));
vi.mock("@/lib/people-api", () => ({ useSevadar: sevadarLookup }));

afterEach(() => {
  cleanup();
  undoMutate.mockReset();
  sevadarLookup.mockReset();
  actions = [];
  perms = new Set([
    "attendance_import.match",
    "attendance_import.delete",
    "attendance_import.bulk",
  ]);
});

function action(overrides: Partial<ImportAction>): ImportAction {
  return {
    id: "a-1",
    actor_user_id: "u-1",
    centre_id: "c-1",
    counts: {},
    created_at: "2026-11-15T01:00:00",
    kind: "MATCH_PERSON",
    reason: null,
    row_count: 47,
    target_id: "s-1",
    target_name: "Rajesh Kumar",
    undo_of_action_id: null,
    undone_at: null,
    undone_by: null,
    ...overrides,
  };
}

describe("LastActionBar", () => {
  it("reads the latest action from the server, so it survives a reload", () => {
    actions = [
      action({ counts: { matched: 47 } }),
      action({ id: "older", counts: { matched: 3 } }),
    ];
    render(<LastActionBar centreId="c-1" notice={null} />);
    expect(
      screen.getByText("Matched 47 check-ins to Rajesh Kumar."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });

  it("names the sevadar from the action read and never looks them up", () => {
    actions = [action({ target_name: "Ravi Kumar", counts: { matched: 2 } })];
    render(<LastActionBar centreId="c-1" notice={null} />);
    expect(
      screen.getByText("Matched 2 check-ins to Ravi Kumar."),
    ).toBeInTheDocument();
    expect(sevadarLookup).not.toHaveBeenCalled();
  });

  it("says how many check-ins were already in SIMS", () => {
    actions = [action({ counts: { matched: 45, already_recorded: 2 } })];
    render(<LastActionBar centreId="c-1" notice={null} />);
    expect(
      screen.getByText(
        "Matched 45 check-ins to Rajesh Kumar. 2 were already in SIMS, so nothing was added for them.",
      ),
    ).toBeInTheDocument();
  });

  it("undoes the whole action through the action undo", async () => {
    actions = [action({ counts: { matched: 47 } })];
    render(<LastActionBar centreId="c-1" notice={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(undoMutate).toHaveBeenCalledTimes(1);
    expect(undoMutate.mock.calls[0][0]).toEqual({
      centreId: "c-1",
      actionId: "a-1",
    });
  });

  it("offers no undo for an undo", () => {
    actions = [
      action({
        kind: "UNDO_ACTION",
        target_id: null,
        undo_of_action_id: "a-0",
        counts: { undone: 47 },
      }),
    ];
    render(<LastActionBar centreId="c-1" notice={null} />);
    expect(
      screen.getByText(
        "Match undone. 47 check-ins are back in the queue to review.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("never says an undone delete brings back a match", () => {
    actions = [
      action({
        kind: "UNDO_ACTION",
        target_id: null,
        undo_of_action_id: "a-0",
        counts: { restored: 3 },
      }),
    ];
    render(<LastActionBar centreId="c-1" notice={null} />);
    const text = screen.getByText(
      "3 check-ins are back in the queue to review.",
    );
    expect(text.textContent).not.toMatch(/match/i);
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("states a delete with its reason and offers undo", () => {
    actions = [
      action({
        kind: "DELETE",
        target_id: null,
        reason: "CONTRACTOR",
        counts: { deleted: 47 },
      }),
    ];
    render(<LastActionBar centreId="c-1" notice={null} />);
    expect(
      screen.getByText("Deleted 47 check-ins. Reason: Contractor."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });

  it("hides undo of a delete from a user who cannot delete", () => {
    perms = new Set(["attendance_import.match"]);
    actions = [
      action({
        kind: "DELETE",
        target_id: null,
        reason: "CONTRACTOR",
        counts: { deleted: 47 },
      }),
    ];
    render(<LastActionBar centreId="c-1" notice={null} />);
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("shows a newer result that made no action, without undo", () => {
    actions = [action({ counts: { matched: 47 } })];
    render(
      <LastActionBar
        centreId="c-1"
        notice={{
          text: "Found suggestions for 14 people who had none.",
          actionId: null,
        }}
      />,
    );
    expect(
      screen.getByText("Found suggestions for 14 people who had none."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Matched 47/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("adds skipped check-ins to the action they belong to", () => {
    actions = [action({ counts: { matched: 46, skipped: 1 } })];
    render(
      <LastActionBar
        centreId="c-1"
        notice={{
          text: "This check-in changed after you opened it. The screen now shows the latest version.",
          actionId: "a-1",
        }}
      />,
    );
    expect(
      screen.getByText("Matched 46 check-ins to Rajesh Kumar."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "This check-in changed after you opened it. The screen now shows the latest version.",
      ),
    ).toBeInTheDocument();
  });

  it("keeps its live region mounted, empty, before the first action", () => {
    const { container, rerender } = render(
      <LastActionBar centreId="c-1" notice={null} />,
    );
    const live = screen.getByRole("status");
    expect(live).toBeEmptyDOMElement();
    expect(container).toHaveTextContent("");
    expect(screen.queryByRole("button")).toBeNull();
    actions = [action({ counts: { matched: 47 } })];
    rerender(<LastActionBar centreId="c-1" notice={null} />);
    expect(screen.getByRole("status")).toBe(live);
    expect(live).toHaveTextContent("Matched 47 check-ins to Rajesh Kumar.");
  });
});
