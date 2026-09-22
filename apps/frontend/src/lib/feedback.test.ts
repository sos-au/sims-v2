import { beforeEach, describe, expect, it, vi } from "vitest";
import { feedback } from "@/lib/feedback";

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(() => "success-id"),
  info: vi.fn(() => "info-id"),
  warning: vi.fn(() => "warning-id"),
  error: vi.fn(() => "error-id"),
  dismiss: vi.fn(),
}));

vi.mock("sonner", () => ({ toast: toastMocks }));

describe("feedback adapter", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("uses the six-second success default and passes stable ids", () => {
    feedback.success({
      id: "attendance:entry-1",
      title: "Attendance recorded",
      description: "The entry was saved.",
    });

    expect(toastMocks.success).toHaveBeenCalledWith("Attendance recorded", {
      id: "attendance:entry-1",
      description: "The entry was saved.",
      duration: 6000,
      closeButton: true,
      action: undefined,
    });
  });

  it("keeps warnings persistent and supports actions", () => {
    const retry = vi.fn();
    feedback.warning({
      title: "Some rows need review",
      description: "Retry the import after correcting the file.",
      action: { label: "Retry", onClick: retry },
    });

    expect(toastMocks.warning).toHaveBeenCalledWith(
      "Some rows need review",
      expect.objectContaining({
        duration: Infinity,
        closeButton: true,
        action: expect.objectContaining({ label: "Retry" }),
      }),
    );
  });

  it("normalizes API failures before emitting persistent errors", () => {
    const normalized = feedback.errorFrom(
      { response: { status: 422, data: { detail: [] } } },
      {
        title: "Could not save attendance",
        description: "Check the highlighted fields and try again.",
      },
    );

    expect(normalized).toMatchObject({
      title: "Could not save attendance",
      description: "Check the highlighted fields and try again.",
      status: 422,
      retryable: false,
    });
    expect(toastMocks.error).toHaveBeenCalledWith(
      "Could not save attendance",
      expect.objectContaining({
        description: "Check the highlighted fields and try again.",
        duration: Infinity,
        closeButton: true,
      }),
    );
  });

  it("does not offer a dead-end access action for denied users", () => {
    feedback.errorFrom(
      { response: { status: 403, data: { detail: "Permission denied" } } },
      {
        title: "Access required",
        description: "Use an account with the required permission.",
      },
    );

    expect(toastMocks.error).toHaveBeenCalledWith(
      "Access required",
      expect.objectContaining({
        action: undefined,
      }),
    );
  });

  it("dismisses by stable id", () => {
    feedback.dismiss("attendance:entry-1");
    expect(toastMocks.dismiss).toHaveBeenCalledWith("attendance:entry-1");
  });
});
