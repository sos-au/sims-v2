import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { InlineFeedback } from "@/components/feedback/inline-feedback";

describe("InlineFeedback", () => {
  it("announces errors, renders field details, and exposes recovery actions", async () => {
    const user = userEvent.setup({ delay: null });
    const onRetry = vi.fn();
    const onDismiss = vi.fn();

    render(
      <InlineFeedback
        title="Could not save person"
        description="Check the highlighted fields and try again."
        fieldErrors={{ Email: "Enter a valid email address." }}
        action={{ label: "Retry", onClick: onRetry }}
        onDismiss={onDismiss}
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveAttribute("aria-live", "assertive");
    expect(alert).toHaveTextContent("Could not save person");
    expect(alert).toHaveTextContent("Email: Enter a valid email address.");

    await user.click(screen.getByRole("button", { name: "Retry" }));
    await user.click(screen.getByRole("button", { name: "Dismiss message" }));

    expect(onRetry).toHaveBeenCalledOnce();
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it("uses a polite status announcement for successful feedback", () => {
    render(
      <InlineFeedback
        variant="success"
        title="Saved"
        description="The profile is up to date."
      />,
    );

    expect(screen.getByRole("status")).toHaveAttribute("aria-live", "polite");
  });

  it("lets a warning use a polite status in place of an alert", () => {
    const { container } = render(
      <InlineFeedback
        variant="warning"
        role="status"
        description="Over demand by 1."
      />,
    );

    const feedback = within(container);
    expect(feedback.queryByRole("alert")).toBeNull();
    expect(feedback.getByRole("status")).toHaveAttribute("aria-live", "polite");
  });
});
