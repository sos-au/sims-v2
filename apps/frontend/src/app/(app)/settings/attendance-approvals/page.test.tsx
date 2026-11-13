import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AttendanceApprovalsSettingsPage from "./page";

let canManage = true;
let canApprove = false;
const settingsEnabled: boolean[] = [];
const save = vi.fn();

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isNational: canManage,
    can: (p: string) => p === "attendance.approve" && canApprove,
    user: { national_permissions: canManage ? ["role.manage"] : [] },
    isLoading: false,
  }),
}));
vi.mock("@/lib/attendance-review-api", () => ({
  useReviewSettings: (enabled = true) => {
    settingsEnabled.push(enabled);
    return {
      data: { max_days_back: 10, max_entries_per_day: 8 },
      isLoading: false,
      isError: false,
    };
  },
  useSaveReviewSettings: () => ({ mutate: save, isPending: false }),
  reviewErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

beforeEach(() => {
  canManage = true;
  canApprove = false;
  settingsEnabled.length = 0;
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
    canApprove = true;
    render(<AttendanceApprovalsSettingsPage />);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.getByText("10")).toBeVisible();
    expect(screen.getByText("8")).toBeVisible();
  });

  it("shows a three-part message and does not fetch without permission", () => {
    canManage = false;
    canApprove = false;
    render(<AttendanceApprovalsSettingsPage />);
    expect(settingsEnabled.every((enabled) => !enabled)).toBe(true);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "You cannot view the approval limits because your role does not include approving attendance. Ask a national administrator if you need them.",
    );
    expect(screen.queryByText("10")).toBeNull();
  });

  it("lets an approver read the limits", () => {
    canManage = false;
    canApprove = true;
    render(<AttendanceApprovalsSettingsPage />);
    expect(settingsEnabled.every(Boolean)).toBe(true);
    expect(screen.getByText("10")).toBeVisible();
  });
});
