import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { IdCardRead } from "@/lib/api-types";
import { CommentDialog } from "./comment-dialog";

const mutate = vi.fn();
const success = vi.fn();

vi.mock("@/lib/id-cards-api", () => ({
  useAddCardComments: () => ({ mutateAsync: mutate, isPending: false }),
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

function open(cards = [card("1"), card("2")]) {
  const onDone = vi.fn();
  render(
    <CommentDialog open onOpenChange={vi.fn()} cards={cards} onDone={onDone} />,
  );
  return onDone;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("CommentDialog", () => {
  it("shows a counter and limits the text to 2000 characters", async () => {
    const user = userEvent.setup({ delay: null });
    open();
    const field = screen.getByLabelText("Comment");
    expect(field).toHaveAttribute("maxLength", "2000");
    expect(screen.getByText("0 of 2000 characters")).toBeInTheDocument();
    await user.type(field, "Hello");
    expect(screen.getByText("5 of 2000 characters")).toBeInTheDocument();
  });

  it("refuses an empty comment in plain words and does not call the server", async () => {
    const user = userEvent.setup({ delay: null });
    open();
    await user.type(screen.getByLabelText("Comment"), "   ");
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Add comment cannot be completed because the comment is empty. Type the comment, then try again.",
    );
    expect(mutate).not.toHaveBeenCalled();
  });

  it("sends the trimmed comment for every selected card and says so", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    const onDone = open();
    await user.type(screen.getByLabelText("Comment"), "  Check photo  ");
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith({
        card_ids: ["1", "2"],
        comment: "Check photo",
      }),
    );
    expect(success).toHaveBeenCalledWith("A comment was added to 2 cards.");
    expect(onDone).toHaveBeenCalled();
  });

  it("names the sevadar and card for one card", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([card("1")]);
    await user.type(screen.getByLabelText("Comment"), "Note");
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    await waitFor(() =>
      expect(success).toHaveBeenCalledWith(
        "A comment was added to Jane Smith1's card (card 36911).",
      ),
    );
  });

  it("says this card when the sevadar has no name", async () => {
    const user = userEvent.setup({ delay: null });
    mutate.mockResolvedValue({});
    open([{ ...card("1"), sevadar_first_name: null, sevadar_last_name: null }]);
    await user.type(screen.getByLabelText("Comment"), "Note");
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    await waitFor(() =>
      expect(success).toHaveBeenCalledWith("A comment was added to this card."),
    );
  });

  it("shows the server message as it is and keeps the dialog open", async () => {
    const user = userEvent.setup({ delay: null });
    const text =
      "Add comment cannot be completed because this ID card no longer exists. Refresh the page, then try again.";
    mutate.mockRejectedValue(new Error(text));
    const onDone = open([card("1")]);
    await user.type(screen.getByLabelText("Comment"), "Note");
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(onDone).not.toHaveBeenCalled();
  });
});
