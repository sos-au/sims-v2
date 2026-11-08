import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { IdCardRead } from "@/lib/api-types";
import { MarkPrintedDialog } from "./mark-printed-dialog";

const mutate = vi.fn();
const success = vi.fn();

vi.mock("@/lib/id-cards-api", () => ({
  useBulkTransitionIdCards: () => ({ mutateAsync: mutate, isPending: false }),
}));
vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...args: unknown[]) => success(...args) },
}));

function card(id: string, overrides: Partial<IdCardRead> = {}): IdCardRead {
  return {
    id,
    card_id: `3691${id}`,
    centre_id: "c1",
    sevadar_id: `sev-${id}`,
    sevadar_first_name: "Jane",
    sevadar_last_name: `Smith${id}`,
    status: "DRAFT",
    issued_at: "2026-10-01T00:00:00Z",
    can_reinstate: false,
    can_issue_new: false,
    printed_before: false,
    download_format: "PDF",
    ...overrides,
  };
}

function open(cards: IdCardRead[]) {
  const onDone = vi.fn();
  render(
    <MarkPrintedDialog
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

describe("MarkPrintedDialog", () => {
  it("asks nothing when every card has a download and none is a reprint", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    const onDone = open([card("1"), card("2", { download_format: "BADGY" })]);
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2"],
        to_status: "PRINTED",
      }),
    );
    expect(success).toHaveBeenCalledWith("2 cards are marked as printed.");
    expect(onDone).toHaveBeenCalled();
  });

  it("asks the format only for cards without a download", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([
      card("1"),
      card("2", { download_format: null }),
      card("3", { download_format: null }),
    ]);
    expect(
      screen.getByText(
        "2 of the 3 selected cards have no recorded download. Choose how they were printed.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Mark printed cannot be completed because the print format is not chosen. Choose PDF, Badgy or Not known, then try again.",
    );
    expect(mutate).not.toHaveBeenCalled();
    await user.click(screen.getByRole("radio", { name: "Badgy" }));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2", "3"],
        to_status: "PRINTED",
        print_format: "BADGY",
      }),
    );
  });

  it("asks one reprint reason only when a card was printed before", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([card("1", { printed_before: true }), card("2")]);
    expect(
      screen.getByText("The reason applies to the reprints only."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Mark printed cannot be completed because no reprint reason is chosen. Choose Damaged or Other, then try again.",
    );
    await user.click(screen.getByRole("radio", { name: "Other" }));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Mark printed cannot be completed because the reprint reason is empty. Type the reason, then try again.",
    );
    const reason = screen.getByLabelText("Reason");
    expect(reason).toHaveAttribute("maxLength", "500");
    await user.type(reason, "Torn at the corner");
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2"],
        to_status: "PRINTED",
        reprint_reason_code: "OTHER",
        reprint_reason: "Torn at the corner",
      }),
    );
  });

  it("sends the Damaged code without text", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([card("1", { printed_before: true })]);
    await user.click(screen.getByRole("radio", { name: "Damaged" }));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1"],
        to_status: "PRINTED",
        reprint_reason_code: "DAMAGED",
      }),
    );
    expect(success).toHaveBeenCalledWith(
      "Jane Smith1's card (card 36911) is marked as printed.",
    );
  });

  it("shows the server's refusal word for word and keeps the dialog open", async () => {
    const user = userEvent.setup({ delay: null });
    const text =
      "Mark printed cannot be completed because Jane Smith1 (card 36911) is Revoked. No cards were changed. Clear that card from the selection, then try again.";
    mutate.mockRejectedValue(
      Object.assign(new Error("Request failed"), {
        isAxiosError: true,
        response: { status: 409, data: { detail: text } },
      }),
    );
    const onDone = open([card("1")]);
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("asks no reason for a reset card and says SIMS records it", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([
      card("1", { printed_before: true, auto_reprint_reason: "Card lost" }),
    ]);
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "1 card was replaced by a QR reset or a new card. SIMS records that reason for it: Card lost.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1"],
        to_status: "PRINTED",
      }),
    );
  });

  it("asks one reason for the other reprints when cards are mixed", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([
      card("1", { printed_before: true, auto_reprint_reason: "Card lost" }),
      card("2", {
        printed_before: true,
        auto_reprint_reason: "New card issued: Moved centre",
      }),
      card("3", { printed_before: true }),
      card("4"),
    ]);
    expect(
      screen.getByText(
        "2 cards were replaced by a QR reset or a new card. SIMS records that reason for them.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Why is 1 card printed again?"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The reason applies to the other reprints only."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Damaged" }));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2", "3", "4"],
        to_status: "PRINTED",
        reprint_reason_code: "DAMAGED",
      }),
    );
  });
});
