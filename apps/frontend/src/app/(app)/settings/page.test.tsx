import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import SettingsPage from "./page";

let user = { isNational: true, perms: ["role.manage"] };

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centreId: "centre-1" }),
}));
vi.mock("@/components/icon", () => ({ Icon: () => <span /> }));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    can: () => false,
    canInCentre: () => false,
    isNational: user.isNational,
    user: { national_permissions: user.perms },
    isLoading: false,
  }),
}));

afterEach(cleanup);

describe("settings hub heading", () => {
  it("has no kicker above the title", () => {
    render(<SettingsPage />);
    const title = screen.getByRole("heading", { level: 1, name: "Settings" });
    expect(title.previousElementSibling).toBeNull();
  });
});

describe("settings hub: Attendance approvals card", () => {
  it("shows for national role.manage", () => {
    user = { isNational: true, perms: ["role.manage"] };
    render(<SettingsPage />);
    expect(
      screen.getByRole("link", { name: /Attendance approvals/ }),
    ).toHaveAttribute("href", "/settings/attendance-approvals");
  });

  it("hides for a centre-scoped role.manage", () => {
    user = { isNational: false, perms: ["role.manage"] };
    render(<SettingsPage />);
    expect(
      screen.queryByRole("link", { name: /Attendance approvals/ }),
    ).toBeNull();
  });

  it("hides for national without role.manage", () => {
    user = { isNational: true, perms: [] };
    render(<SettingsPage />);
    expect(
      screen.queryByRole("link", { name: /Attendance approvals/ }),
    ).toBeNull();
  });
});
