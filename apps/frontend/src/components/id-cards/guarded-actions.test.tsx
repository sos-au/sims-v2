import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { GuardedActions } from "./guarded-actions";

afterEach(cleanup);

function bar(blockedReason: string | null) {
  return (
    <GuardedActions
      actions={[{ key: "go", label: "Go", blockedReason, onAction: () => {} }]}
    />
  );
}

describe("GuardedActions", () => {
  it("does not show an old reason again after the action was possible", async () => {
    const user = userEvent.setup({ delay: null });
    const { rerender } = render(bar("Go cannot be started because of A."));
    await user.click(screen.getByRole("button", { name: "Go" }));
    expect(screen.getByText(/because of A/)).toBeInTheDocument();
    rerender(bar(null));
    rerender(bar("Go cannot be started because of B."));
    expect(screen.queryByText(/because of/)).not.toBeInTheDocument();
  });
});

describe("GuardedActions layout", () => {
  it("keeps buttons without a group label in one row with one gap", () => {
    render(
      <GuardedActions
        actions={[
          { key: "a", label: "A", blockedReason: null, onAction: () => {} },
          {
            key: "b",
            label: "B",
            blockedReason: "B is blocked.",
            onAction: () => {},
          },
          {
            key: "c",
            label: "C",
            group: "More",
            blockedReason: null,
            onAction: () => {},
          },
        ]}
      />,
    );
    const a = screen.getByRole("button", { name: "A" });
    const b = screen.getByRole("button", { name: "B" });
    expect(a.parentElement).toBe(b.parentElement);
    expect(a.parentElement).toHaveClass("guarded-actions__group-buttons");
    const more = screen.getByRole("group", { name: "More" });
    expect(screen.getByRole("button", { name: "C" }).parentElement).toHaveClass(
      "guarded-actions__group-buttons",
    );
    expect(more).not.toContainElement(a);
  });
});

describe("GuardedActions tone", () => {
  it("gives a danger action a quiet danger outline", () => {
    render(
      <GuardedActions
        actions={[
          {
            key: "keep",
            label: "Keep",
            blockedReason: null,
            onAction: () => {},
          },
          {
            key: "end",
            label: "End",
            tone: "danger",
            blockedReason: null,
            onAction: () => {},
          },
        ]}
      />,
    );
    expect(screen.getByRole("button", { name: "End" })).toHaveClass(
      "btn",
      "btn-ghost",
      "btn-quiet-danger",
    );
    expect(screen.getByRole("button", { name: "Keep" })).not.toHaveClass(
      "btn-quiet-danger",
    );
  });
});
