import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { normalizeApiError } from "@/lib/api-error";
import {
  ApprovalNeededDialog,
  BackDatedBadge,
  ModifiedBadge,
  SENT_FOR_APPROVAL_MESSAGE,
} from "./approval-needed-dialog";
import { isReviewRequired } from "@/lib/attendance-review-api";

afterEach(cleanup);

const detail = {
  code: "ATTENDANCE_REVIEW_REQUIRED" as const,
  message: "Needs approval.",
  back_dated: true,
  over_daily_cap: false,
};

function renderDialog(
  over: Partial<React.ComponentProps<typeof ApprovalNeededDialog>> = {},
) {
  const onSubmit = vi.fn();
  const onCancel = vi.fn();
  render(
    <ApprovalNeededDialog
      open
      onSubmit={onSubmit}
      onCancel={onCancel}
      pending={false}
      {...over}
    />,
  );
  return { onSubmit, onCancel };
}

describe("ApprovalNeededDialog", () => {
  it("shows the exact title and text, with no limits or trigger lines", () => {
    renderDialog();
    const dialog = screen.getByRole("dialog", { name: "Approval needed" });
    expect(dialog).toBeVisible();
    expect(
      screen.getByText(
        "You appear to be adding attendance that needs to be reviewed. An approver must approve it before it is added to the sevadar's profile or counted in attendance totals.",
      ),
    ).toBeVisible();
    expect(within(dialog).queryByRole("list")).toBeNull();
    expect(dialog).not.toHaveTextContent(/\d+ (days|manual)/);
    expect(dialog).not.toHaveTextContent(/more than|already added/i);
  });

  it("labels the reason field with the new hint", () => {
    renderDialog();
    expect(screen.getByLabelText("Reason for the approver")).toBeVisible();
    expect(
      screen.getByText(
        "Give a reason so the approver can review this record. 5 to 500 characters.",
      ),
    ).toBeVisible();
  });

  it("keeps Send for approval disabled until the reason has 5 characters", async () => {
    const user = userEvent.setup({ delay: null });
    const { onSubmit } = renderDialog();
    const send = screen.getByRole("button", { name: "Send for approval" });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("Reason for the approver"), "abcd");
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("Reason for the approver"), "e");
    expect(send).toBeEnabled();
    await user.click(send);
    expect(onSubmit).toHaveBeenCalledWith("abcde");
  });

  it("disables Send while pending and ties the error to the field", async () => {
    const user = userEvent.setup({ delay: null });
    renderDialog({ pending: true, error: "No longer needs approval." });
    await user.type(
      screen.getByLabelText("Reason for the approver"),
      "valid reason",
    );
    expect(
      screen.getByRole("button", { name: "Send for approval" }),
    ).toBeDisabled();
    const field = screen.getByLabelText("Reason for the approver");
    expect(field).toHaveAccessibleDescription(
      expect.stringContaining("No longer needs approval."),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "No longer needs approval.",
    );
  });

  it("cannot be cancelled while a send is in flight", async () => {
    const user = userEvent.setup({ delay: null });
    const { onCancel } = renderDialog({ pending: true });
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(onCancel).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeVisible();
  });

  it("Cancel and Esc both call onCancel", async () => {
    const user = userEvent.setup({ delay: null });
    const { onCancel } = renderDialog();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(2);
  });
});

describe("review-required detail", () => {
  const conflict = (data: unknown) => ({
    response: { status: 409, data: { detail: data } },
  });

  it("recognises the object detail and ignores other 409s", () => {
    expect(isReviewRequired(conflict(detail))).toEqual(detail);
    expect(isReviewRequired(conflict("Some other refusal."))).toBeNull();
    expect(isReviewRequired({ response: { status: 500 } })).toBeNull();
  });

  it("never shows a generic or object error for an object detail", () => {
    const result = normalizeApiError(conflict(detail), {
      title: "Could not add attendance",
      description: "Try again.",
    });
    expect(result.description).toBe("Needs approval.");
  });
});

describe("BackDatedBadge", () => {
  it("is text, not colour alone", () => {
    render(<BackDatedBadge />);
    expect(screen.getByText("Back-dated")).toBeVisible();
  });
});

describe("ModifiedBadge", () => {
  it("is text, not colour alone", () => {
    render(<ModifiedBadge />);
    expect(screen.getByText("Modified")).toBeVisible();
  });
});

it("exports the success message verbatim", () => {
  expect(SENT_FOR_APPROVAL_MESSAGE).toBe(
    "Sent for approval. It will show on the profile after an approver approves it.",
  );
});
