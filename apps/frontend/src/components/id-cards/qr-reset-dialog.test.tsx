import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QrResetDialog } from "./qr-reset-dialog";

const resetMutate = vi.fn();
const success = vi.fn();

vi.mock("@/lib/people-api", () => ({
  useResetQrCode: () => ({ mutateAsync: resetMutate, isPending: false }),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...args: unknown[]) => success(...args) },
}));

function renderDialog(onOpenChange = vi.fn()) {
  render(
    <QrResetDialog
      open
      onOpenChange={onOpenChange}
      sevadarId="sev-1"
      sevadarName="Jane Smith"
    />,
  );
  return onOpenChange;
}

describe("QrResetDialog", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("offers the three reasons", () => {
    renderDialog();
    expect(
      screen.getByRole("radio", { name: "Card damaged and returned" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("radio", { name: "Card lost" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Other" })).toBeInTheDocument();
  });

  it("asks for a reason before it calls the server", async () => {
    const user = userEvent.setup({ delay: null });
    renderDialog();
    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose why you are resetting the QR code.",
    );
    expect(resetMutate).not.toHaveBeenCalled();
  });

  it("reset popup needs text for Other and sends the right body", async () => {
    const user = userEvent.setup({ delay: null });
    resetMutate.mockResolvedValue({});
    const onOpenChange = renderDialog();

    expect(screen.queryByLabelText("Reason")).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Other" }));
    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Type the reason for the QR reset.",
    );
    expect(resetMutate).not.toHaveBeenCalled();

    const reason = screen.getByLabelText("Reason");
    expect(reason).toHaveAttribute("maxLength", "500");
    await user.type(reason, "  Sevadar asked for a new card  ");
    await user.click(screen.getByRole("button", { name: "Reset QR code" }));

    await waitFor(() =>
      expect(resetMutate).toHaveBeenCalledWith({
        reason_code: "OTHER",
        reason: "Sevadar asked for a new card",
      }),
    );
    expect(success).toHaveBeenCalledWith(
      "Jane Smith's QR code is reset. Print the new card.",
    );
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("clears the message when the operator picks a choice or types", async () => {
    const user = userEvent.setup({ delay: null });
    renderDialog();
    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Other" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Type the reason for the QR reset.",
    );
    await user.type(screen.getByLabelText("Reason"), "A");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("sends only the reason code for a listed reason", async () => {
    const user = userEvent.setup({ delay: null });
    resetMutate.mockResolvedValue({});
    renderDialog();
    await user.click(screen.getByRole("radio", { name: "Card lost" }));
    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    await waitFor(() =>
      expect(resetMutate).toHaveBeenCalledWith({ reason_code: "CARD_LOST" }),
    );
  });

  it("shows the server's message word for word", async () => {
    const user = userEvent.setup({ delay: null });
    const detail =
      "Reset QR code cannot be completed because Jane Smith (card 336914) is Revoked. Choose Reinstate card or Issue new card on the profile instead.";
    resetMutate.mockRejectedValue({
      response: { status: 409, data: { detail } },
    });
    const onOpenChange = renderDialog();
    await user.click(
      screen.getByRole("radio", { name: "Card damaged and returned" }),
    );
    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
    expect(screen.getByRole("alert").textContent).toBe(detail);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });
});
