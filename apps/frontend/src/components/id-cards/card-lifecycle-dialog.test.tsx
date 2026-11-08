import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CardLifecycleDialog } from "./card-lifecycle-dialog";

const reinstateMutate = vi.fn();
const issueNewMutate = vi.fn();
const success = vi.fn();

vi.mock("@/lib/id-cards-api", () => ({
  useReinstateCard: () => ({ mutateAsync: reinstateMutate, isPending: false }),
  useIssueNewCard: () => ({ mutateAsync: issueNewMutate, isPending: false }),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...args: unknown[]) => success(...args) },
}));

function renderDialog(action: "reinstate" | "issue-new") {
  const onOpenChange = vi.fn();
  render(
    <CardLifecycleDialog
      open
      onOpenChange={onOpenChange}
      action={action}
      cardRowId="row-1"
      cardId="336914"
      sevadarName="Jane Smith"
    />,
  );
  return onOpenChange;
}

describe("CardLifecycleDialog", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("needs a typed reason before it reinstates the card", async () => {
    const user = userEvent.setup({ delay: null });
    reinstateMutate.mockResolvedValue({});
    const onOpenChange = renderDialog("reinstate");

    expect(
      screen.getByRole("heading", { name: "Reinstate Jane Smith's card?" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reinstate card" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Type why you are reinstating this card.",
    );
    expect(reinstateMutate).not.toHaveBeenCalled();

    const reason = screen.getByLabelText("Reason");
    expect(reason).toHaveAttribute("maxLength", "500");
    await user.type(reason, " Back from overseas ");
    await user.click(screen.getByRole("button", { name: "Reinstate card" }));

    await waitFor(() =>
      expect(reinstateMutate).toHaveBeenCalledWith({
        reason: "Back from overseas",
      }),
    );
    expect(issueNewMutate).not.toHaveBeenCalled();
    expect(success).toHaveBeenCalledWith(
      "Jane Smith's card (card 336914) is reinstated.",
    );
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("clears the missing reason message when the operator types", async () => {
    const user = userEvent.setup({ delay: null });
    renderDialog("reinstate");
    await user.click(screen.getByRole("button", { name: "Reinstate card" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Reason"), "B");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps the server's message while the operator edits the reason", async () => {
    const user = userEvent.setup({ delay: null });
    const detail =
      "Reinstate card cannot be completed because Jane Smith (card 336914) is not Active. Change Jane Smith's sevadar status to Active on the profile, then try again.";
    reinstateMutate.mockRejectedValue({
      response: { status: 409, data: { detail } },
    });
    renderDialog("reinstate");
    await user.type(screen.getByLabelText("Reason"), "Back");
    await user.click(screen.getByRole("button", { name: "Reinstate card" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);

    await user.type(screen.getByLabelText("Reason"), " home");
    expect(screen.getByRole("alert")).toHaveTextContent(detail);
  });

  it("issues a new card with the typed reason", async () => {
    const user = userEvent.setup({ delay: null });
    issueNewMutate.mockResolvedValue({});
    renderDialog("issue-new");

    expect(
      screen.getByRole("heading", { name: "Issue a new card for Jane Smith?" }),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Reason"), "Old card was lost");
    await user.click(screen.getByRole("button", { name: "Issue new card" }));

    await waitFor(() =>
      expect(issueNewMutate).toHaveBeenCalledWith({
        reason: "Old card was lost",
      }),
    );
    expect(success).toHaveBeenCalledWith(
      "A new card is ready to print for Jane Smith (card 336914).",
    );
  });

  it("shows the server's message word for word", async () => {
    const user = userEvent.setup({ delay: null });
    const detail =
      "Issue new card cannot be completed because Jane Smith (card 336914) is not Active. Change Jane Smith's sevadar status to Active on the profile, then try again.";
    issueNewMutate.mockRejectedValue({
      response: { status: 409, data: { detail } },
    });
    const onOpenChange = renderDialog("issue-new");
    await user.type(screen.getByLabelText("Reason"), "Old card was lost");
    await user.click(screen.getByRole("button", { name: "Issue new card" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(detail);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("shows a refusal from a role check word for word too", async () => {
    const user = userEvent.setup({ delay: null });
    const detail =
      "Reinstate card cannot be completed because your role does not allow it at Melbourne. Ask your administrator for access, then try again.";
    reinstateMutate.mockRejectedValue({
      response: { status: 403, data: { detail } },
    });
    renderDialog("reinstate");
    await user.type(screen.getByLabelText("Reason"), "Back");
    await user.click(screen.getByRole("button", { name: "Reinstate card" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(detail);
  });
});
