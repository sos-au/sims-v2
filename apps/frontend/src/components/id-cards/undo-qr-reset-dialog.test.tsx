import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { IdCardStatus } from "@/lib/api-types";
import { UndoQrResetDialog } from "./undo-qr-reset-dialog";

const undoMutate = vi.fn();
const success = vi.fn();

vi.mock("@/lib/people-api", () => ({
  useUndoQrReset: () => ({ mutateAsync: undoMutate, isPending: false }),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...args: unknown[]) => success(...args) },
}));

const PRINTED_WARNING =
  "The new card was already printed. If you undo, the new card will stop working at check-in, and the old card will work again.";
const GIVEN_WARNING =
  "The new card was already given to the sevadar. If you undo, the new card will stop working at check-in, and the old card will work again.";

function renderDialog(currentStatus: IdCardStatus | null) {
  const onOpenChange = vi.fn();
  render(
    <UndoQrResetDialog
      open
      onOpenChange={onOpenChange}
      sevadarId="sev-1"
      sevadarName="Jane Smith"
      currentStatus={currentStatus}
    />,
  );
  return onOpenChange;
}

describe("UndoQrResetDialog", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("undo warns when new card printed and confirms the cancel", async () => {
    const user = userEvent.setup({ delay: null });
    undoMutate.mockResolvedValue({});
    const onOpenChange = renderDialog("PRINTED");

    expect(screen.getByText(PRINTED_WARNING)).toBeInTheDocument();
    expect(undoMutate).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Undo QR reset" }));

    await waitFor(() =>
      expect(undoMutate).toHaveBeenCalledWith({ confirm_cancel_printed: true }),
    );
    expect(success).toHaveBeenCalledWith(
      "The QR reset for Jane Smith is undone. The old card works again.",
    );
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("uses the given to sevadar wording for a handed-over card", () => {
    renderDialog("ACTIVE");
    expect(screen.getByText(GIVEN_WARNING)).toBeInTheDocument();
    expect(screen.queryByText(PRINTED_WARNING)).not.toBeInTheDocument();
  });

  it("does not send the cancel when the operator backs out", async () => {
    const user = userEvent.setup({ delay: null });
    const onOpenChange = renderDialog("PRINTED");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(undoMutate).not.toHaveBeenCalled();
  });

  it("asks a simple confirm when the new card is not printed", async () => {
    const user = userEvent.setup({ delay: null });
    undoMutate.mockResolvedValue({});
    renderDialog("DRAFT");

    expect(screen.queryByText(PRINTED_WARNING)).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "The old card will work again at check-in, and the new card will be cancelled.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Undo QR reset" }));
    await waitFor(() =>
      expect(undoMutate).toHaveBeenCalledWith({
        confirm_cancel_printed: false,
      }),
    );
  });

  it("shows the server's message word for word", async () => {
    const user = userEvent.setup({ delay: null });
    const detail =
      "Undo QR reset cannot be completed because Jane Smith has no earlier QR code to turn back on. Use Reset QR code if the card needs a new code.";
    undoMutate.mockRejectedValue({
      response: { status: 409, data: { detail } },
    });
    renderDialog("DRAFT");
    await user.click(screen.getByRole("button", { name: "Undo QR reset" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(detail);
  });
});
