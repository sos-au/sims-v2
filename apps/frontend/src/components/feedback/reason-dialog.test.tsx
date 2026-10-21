import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ReasonDialog } from "@/components/feedback/reason-dialog";

describe("ReasonDialog", () => {
  it("requires a meaningful reason before invoking the action", async () => {
    const user = userEvent.setup({ delay: null });
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const onOpenChange = vi.fn();

    render(
      <ReasonDialog
        open
        onOpenChange={onOpenChange}
        title="Reject request"
        description="Explain why this request cannot proceed."
        reasonLabel="Rejection reason"
        minLength={5}
        onConfirm={onConfirm}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Enter at least 5 characters",
    );
    expect(onConfirm).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("Rejection reason"), "Not eligible");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(onConfirm).toHaveBeenCalledWith("Not eligible"));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
