import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";

describe("ConfirmDialog", () => {
  it("keeps the dialog open with normalized feedback when confirmation fails", async () => {
    const user = userEvent.setup({ delay: null });
    const onConfirm = vi
      .fn()
      .mockRejectedValueOnce({
        response: {
          status: 422,
          data: { detail: [{ loc: ["body", "name"], msg: "Required" }] },
        },
      })
      .mockResolvedValueOnce(undefined);
    const onOpenChange = vi.fn();

    render(
      <ConfirmDialog
        open
        onOpenChange={onOpenChange}
        title="Archive role?"
        description="The role will no longer be available for assignment."
        consequences={["Existing assignments remain unchanged."]}
        confirmLabel="Archive"
        onConfirm={onConfirm}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Archive" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not complete this action",
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);

    await user.click(screen.getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(onConfirm).toHaveBeenCalledTimes(2);
  });
});
