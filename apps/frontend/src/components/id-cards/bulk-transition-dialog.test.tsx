import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { IdCardRead } from "@/lib/api-types";
import { BulkTransitionDialog, type BulkKind } from "./bulk-transition-dialog";

const mutate = vi.fn();
const success = vi.fn();

vi.mock("@/lib/id-cards-api", () => ({
  useBulkTransitionIdCards: () => ({ mutateAsync: mutate, isPending: false }),
}));
vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...args: unknown[]) => success(...args) },
}));

function card(id: string): IdCardRead {
  return {
    id,
    card_id: `3691${id}`,
    centre_id: "c1",
    sevadar_id: `sev-${id}`,
    sevadar_first_name: "Jane",
    sevadar_last_name: `Smith${id}`,
    status: "PRINTED",
    issued_at: "2026-10-01T00:00:00Z",
    can_reinstate: false,
    can_issue_new: false,
    printed_before: false,
  };
}

function open(kind: BulkKind, cards = [card("1"), card("2")]) {
  const onDone = vi.fn();
  render(
    <BulkTransitionDialog
      kind={kind}
      open
      onOpenChange={vi.fn()}
      cards={cards}
      onDone={onDone}
    />,
  );
  return onDone;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("BulkTransitionDialog", () => {
  it("needs a reason for Given to sevadar and sends SELF handover", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    const onDone = open("ACTIVE");
    await user.click(screen.getByRole("button", { name: "Given to sevadar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Given to sevadar cannot be completed because the reason is empty. Type the reason, then try again.",
    );
    expect(mutate).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText("Reason"), "Collected at the desk");
    await user.click(screen.getByRole("button", { name: "Given to sevadar" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2"],
        to_status: "ACTIVE",
        reason: "Collected at the desk",
        handover: { handed_to: "SELF", handover_details: null },
      }),
    );
    expect(success).toHaveBeenCalledWith(
      "2 cards are marked as given to the sevadar.",
    );
    expect(onDone).toHaveBeenCalled();
  });

  it("asks who collected the cards when someone else did", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open("ACTIVE");
    await user.type(screen.getByLabelText("Reason"), "Desk handover");
    await user.click(screen.getByRole("radio", { name: "Someone else" }));
    await user.click(screen.getByRole("button", { name: "Given to sevadar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Given to sevadar cannot be completed because who collected the card is empty. Type who collected the card, then try again.",
    );
    const details = screen.getByLabelText("Who collected the card");
    expect(details).toHaveAttribute("maxLength", "255");
    await user.type(details, "Her husband");
    await user.click(screen.getByRole("button", { name: "Given to sevadar" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2"],
        to_status: "ACTIVE",
        reason: "Desk handover",
        handover: { handed_to: "OTHER", handover_details: "Her husband" },
      }),
    );
  });

  it("revokes with a required reason of at most 500 characters", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open("REVOKED", [card("1"), card("2")]);
    expect(screen.getByLabelText("Reason")).toHaveAttribute("maxLength", "500");
    await user.click(screen.getByRole("button", { name: "Revoke card" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Revoke card cannot be completed because the reason is empty. Type the reason, then try again.",
    );
    await user.type(screen.getByLabelText("Reason"), "Cards were lost");
    await user.click(screen.getByRole("button", { name: "Revoke card" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2"],
        to_status: "REVOKED",
        reason: "Cards were lost",
      }),
    );
    expect(success).toHaveBeenCalledWith("2 cards are revoked.");
  });

  it("shows a refusal word for word and keeps the selection", async () => {
    const user = userEvent.setup({ delay: null });
    const text =
      "Revoke card cannot be completed because Jane Smith1 (card 36911) is Revoked. No cards were changed. Clear that card from the selection, then try again.";
    mutate.mockRejectedValue(
      Object.assign(new Error("Request failed"), {
        isAxiosError: true,
        response: { status: 409, data: { detail: text } },
      }),
    );
    const onDone = open("REVOKED");
    await user.type(screen.getByLabelText("Reason"), "Lost");
    await user.click(screen.getByRole("button", { name: "Revoke card" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(onDone).not.toHaveBeenCalled();
  });
});
