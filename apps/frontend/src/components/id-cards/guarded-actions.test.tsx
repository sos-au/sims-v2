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
