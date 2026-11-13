import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AttendanceApprovalsSettingsPage from "./page";

let canManage = true;
const save = vi.fn();

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isNational: canManage,
    user: { national_permissions: canManage ? ["role.manage"] : [] },
    isLoading: false,
  }),
}));
vi.mock("@/lib/attendance-review-api", () => ({
  useReviewSettings: () => ({
    data: { max_days_back: 10, max_entries_per_day: 8 },
    isLoading: false,
    isError: false,
  }),
  useSaveReviewSettings: () => ({ mutate: save, isPending: false }),
  reviewErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

beforeEach(() => {
  canManage = true;
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("attendance approvals settings", () => {
  it("saves both numbers", async () => {
    const user = userEvent.setup();
    render(<AttendanceApprovalsSettingsPage />);
    const days = screen.getByLabelText(/Days back/);
    const perDay = screen.getByLabelText(/Manual records per day/);
    expect(days).toHaveValue(10);
    expect(perDay).toHaveValue(8);
    await user.clear(days);
    await user.type(days, "14");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(save).toHaveBeenCalledWith(
      { max_days_back: 14, max_entries_per_day: 8 },
      expect.any(Object),
    );
  });

  it.each(["101", "-1", "2.5", ""])("refuses %j", async (value) => {
    const user = userEvent.setup();
    render(<AttendanceApprovalsSettingsPage />);
    const days = screen.getByLabelText(/Days back/);
    await user.clear(days);
    if (value) await user.type(days, value);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(save).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Enter a whole number from 0 to 100.",
    );
  });

  it("accepts the limits 0 and 100", async () => {
    const user = userEvent.setup();
    render(<AttendanceApprovalsSettingsPage />);
    const days = screen.getByLabelText(/Days back/);
    const perDay = screen.getByLabelText(/Manual records per day/);
    await user.clear(days);
    await user.type(days, "0");
    await user.clear(perDay);
    await user.type(perDay, "100");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(save).toHaveBeenCalledWith(
      { max_days_back: 0, max_entries_per_day: 100 },
      expect.any(Object),
    );
  });

  it("is read-only without national role.manage", () => {
    canManage = false;
    render(<AttendanceApprovalsSettingsPage />);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.getByText("10")).toBeVisible();
    expect(screen.getByText("8")).toBeVisible();
  });
});
