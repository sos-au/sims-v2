import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AttendanceApprovalsSettingsPage from "./page";

let canManage = true;
let canApprove = false;
const settingsEnabled: boolean[] = [];
const save = vi.fn();
let settingsData = {
  max_days_back: 10,
  max_days_back_enabled: true,
  max_entries_per_day: 8,
  max_entries_per_day_enabled: true,
};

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
      data: settingsData,
      isLoading: false,
      isError: false,
    };
  },
  useSaveReviewSettings: () => ({ mutate: save, isPending: false }),
  reviewErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

beforeEach(() => {
  settingsData = {
    max_days_back: 10,
    max_days_back_enabled: true,
    max_entries_per_day: 8,
    max_entries_per_day_enabled: true,
  };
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
      {
        max_days_back: 14,
        max_days_back_enabled: true,
        max_entries_per_day: 8,
        max_entries_per_day_enabled: true,
      },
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
      {
        max_days_back: 0,
        max_days_back_enabled: true,
        max_entries_per_day: 100,
        max_entries_per_day_enabled: true,
      },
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

  describe("No limit boxes", () => {
    const off = {
      max_days_back: 10,
      max_days_back_enabled: false,
      max_entries_per_day: 10,
      max_entries_per_day_enabled: true,
    };

    it("links each No limit box to its field", () => {
      settingsData = off;
      render(<AttendanceApprovalsSettingsPage />);
      const boxes = screen.getAllByRole("checkbox", { name: "No limit" });
      expect(boxes[0]).toHaveAccessibleDescription(
        "Days back before approval is needed",
      );
      expect(boxes[1]).toHaveAccessibleDescription(
        "Manual records per day before approval is needed",
      );
    });

    it("greys out a limit that is off and keeps its number", () => {
      settingsData = off;
      render(<AttendanceApprovalsSettingsPage />);
      const boxes = screen.getAllByRole("checkbox", { name: "No limit" });
      expect(boxes[0]).toBeChecked();
      expect(boxes[1]).not.toBeChecked();
      const days = screen.getByLabelText(/Days back/);
      expect(days).toBeDisabled();
      expect(days).toHaveValue(10);
    });

    it("turns a limit back on with the kept number", async () => {
      const user = userEvent.setup();
      settingsData = {
        ...off,
        max_entries_per_day_enabled: false,
      };
      render(<AttendanceApprovalsSettingsPage />);
      await user.click(
        screen.getAllByRole("checkbox", { name: "No limit" })[0],
      );
      const days = screen.getByLabelText(/Days back/);
      await user.clear(days);
      await user.type(days, "7");
      await user.click(screen.getByRole("button", { name: "Save" }));
      expect(save).toHaveBeenCalledWith(
        {
          max_days_back: 7,
          max_days_back_enabled: true,
          max_entries_per_day: 10,
          max_entries_per_day_enabled: false,
        },
        expect.any(Object),
      );
    });

    it("sends the last valid number when a limit is off and the field is empty", async () => {
      const user = userEvent.setup();
      render(<AttendanceApprovalsSettingsPage />);
      const days = screen.getByLabelText(/Days back/);
      await user.clear(days);
      await user.click(
        screen.getAllByRole("checkbox", { name: "No limit" })[0],
      );
      await user.click(screen.getByRole("button", { name: "Save" }));
      expect(screen.queryByRole("alert")).toBeNull();
      expect(save).toHaveBeenCalledWith(
        {
          max_days_back: 10,
          max_days_back_enabled: false,
          max_entries_per_day: 8,
          max_entries_per_day_enabled: true,
        },
        expect.any(Object),
      );
    });

    it("says so when both limits are off", () => {
      settingsData = { ...off, max_entries_per_day_enabled: false };
      render(<AttendanceApprovalsSettingsPage />);
      expect(
        screen.getByText(
          "Both limits are off, so manual records never wait for approval.",
        ),
      ).toBeVisible();
    });

    it("shows No limit to a read-only viewer", () => {
      canManage = false;
      canApprove = true;
      settingsData = off;
      render(<AttendanceApprovalsSettingsPage />);
      expect(screen.getByText("No limit")).toBeVisible();
      expect(screen.getByText("10")).toBeVisible();
    });
  });
});
