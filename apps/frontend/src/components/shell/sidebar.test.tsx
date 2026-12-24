import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Sidebar } from "./sidebar";
import { isTourCoordinatorOnly } from "@/lib/tour-allocation";

const useCurrentUser = vi.fn();

let pathname = "/";
const reviewCount = vi.fn((_enabled: boolean) => ({ data: 0 }));
const queueOn = vi.fn((_enabled: boolean) => ({
  data: true as boolean | undefined,
}));

vi.mock("@/lib/attendance-review-api", () => ({
  useReviewCount: (enabled: boolean) => reviewCount(enabled),
  useReviewQueueOn: (enabled: boolean) => queueOn(enabled),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => useCurrentUser(),
}));

vi.mock("@/components/icon", () => ({
  Icon: ({ name }: { name: string }) => <span data-testid={`icon-${name}`} />,
}));

function signedIn(permissions: string[], roles: string[]) {
  useCurrentUser.mockReturnValue({
    user: {
      roles,
      is_national: false,
      national_permissions: [],
      permissions_by_centre: { perth: permissions },
    },
    isTourOnly: isTourCoordinatorOnly({ roles, permissions }),
    can: (permission: string | string[]) =>
      (Array.isArray(permission) ? permission : [permission]).some((item) =>
        permissions.includes(item),
      ),
    hasRole: (role: string | string[]) =>
      (Array.isArray(role) ? role : [role]).some((item) =>
        roles.includes(item),
      ),
    fullName: "Test User",
    highestRoleLabel: roles[0] ?? null,
  });
}

describe("Sidebar Tour EOI authorization", () => {
  it("shows tour links including Prashad for a coordinator and preserves independent grants", () => {
    const grants = ["tour_eoi.read", "tour_eoi.allocate"];
    signedIn(grants, ["TOUR_COORDINATOR"]);
    const view = render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.getAllByRole("link").map((l) => l.getAttribute("href")),
    ).toEqual(["/tour-eoi", "/tour-eoi/allocation", "/tour-prashad"]);
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
    signedIn([...grants, "sangat.read"], ["TOUR_COORDINATOR", "VIEWER"]);
    view.rerender(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.getByRole("link", { name: "Sangat and Households" }),
    ).toBeVisible();
  });
  afterEach(cleanup);

  beforeEach(() => {
    useCurrentUser.mockReset();
  });

  it("shows Tour EOIs for any role with the tour_eoi.read permission", () => {
    signedIn(["tour_eoi.read"], ["CENTRE_ADMIN"]);
    const { unmount } = render(
      <Sidebar collapsed={false} onToggle={vi.fn()} />,
    );
    expect(screen.getByRole("link", { name: /Tour EOIs/ })).toBeVisible();
    unmount();

    signedIn([], ["NATIONAL_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.queryByRole("link", { name: /Tour EOIs/ }),
    ).not.toBeInTheDocument();
  });
});

describe("Sidebar QR-only", () => {
  afterEach(cleanup);

  it("shows only QR check-in and Sign out", () => {
    useCurrentUser.mockReturnValue({
      can: () => true,
      hasRole: () => true,
      fullName: "Gate Person",
      highestRoleLabel: "QR check-in",
      isQrOnly: true,
    });
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAccessibleName(/QR check-in/);
    expect(links[0]).toHaveAttribute("href", "/check-in");
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
  });
});

describe("Sidebar Attendance Approvals", () => {
  afterEach(() => {
    pathname = "/";
    cleanup();
  });

  beforeEach(() => {
    useCurrentUser.mockReset();
    reviewCount.mockReset();
    reviewCount.mockReturnValue({ data: 4 });
    queueOn.mockReset();
    queueOn.mockReturnValue({ data: true });
  });

  it("shows the item with the waiting count for approvers", () => {
    signedIn(["attendance.approve", "sevadar.read"], ["CENTRE_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    const link = screen.getByRole("link", { name: /Attendance Approvals/ });
    expect(link).toHaveAttribute("href", "/attendance/approvals");
    expect(link).toHaveTextContent("4");
    expect(reviewCount).toHaveBeenCalledWith(true);
  });

  it("names the count for assistive technology", () => {
    signedIn(["attendance.approve"], ["CENTRE_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.getByRole("link", { name: /Attendance Approvals, 4 waiting/ }),
    ).toBeVisible();
  });

  it("shows the item without a count for manual-entry users", () => {
    signedIn(["attendance.manual"], ["COORDINATOR"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    const link = screen.getByRole("link", { name: /Attendance Approvals/ });
    expect(link).not.toHaveTextContent("4");
    expect(reviewCount).toHaveBeenCalledWith(false);
  });

  it("hides the item from a manual-only user while both limits are off", () => {
    queueOn.mockReturnValue({ data: false });
    signedIn(["attendance.manual"], ["COORDINATOR"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.queryByRole("link", { name: /Attendance Approvals/ }),
    ).toBeNull();
    expect(queueOn).toHaveBeenCalledWith(true);
  });

  it("keeps the item hidden for a manual-only user while the status loads", () => {
    queueOn.mockReturnValue({ data: undefined });
    signedIn(["attendance.manual"], ["COORDINATOR"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.queryByRole("link", { name: /Attendance Approvals/ }),
    ).toBeNull();
  });

  it("shows the item to an approver whatever the queue status", () => {
    queueOn.mockReturnValue({ data: false });
    signedIn(["attendance.approve"], ["CENTRE_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.getByRole("link", { name: /Attendance Approvals/ }),
    ).toBeVisible();
    expect(queueOn).toHaveBeenCalledWith(false);
  });

  it("hides the item without either permission", () => {
    signedIn(["sevadar.read"], ["VIEWER"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.queryByRole("link", { name: /Attendance Approvals/ }),
    ).toBeNull();
  });

  it("lights only Attendance Approvals on its own page", () => {
    pathname = "/attendance/approvals";
    signedIn(["attendance.approve", "sevadar.read"], ["CENTRE_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.getByRole("link", { name: /Attendance Approvals/ }),
    ).toHaveClass("active");
    expect(
      screen.getByRole("link", { name: /Sevadar Attendance/ }),
    ).not.toHaveClass("active");
  });

  it("still lights Sevadar Attendance on /attendance", () => {
    pathname = "/attendance";
    signedIn(["attendance.approve", "sevadar.read"], ["CENTRE_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.getByRole("link", { name: /Sevadar Attendance/ }),
    ).toHaveClass("active");
  });

  it("gives QR-only users no approvals item", () => {
    useCurrentUser.mockReturnValue({
      can: () => true,
      hasRole: () => true,
      fullName: "Gate Person",
      highestRoleLabel: "QR check-in",
      isQrOnly: true,
    });
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.queryByRole("link", { name: /Attendance Approvals/ }),
    ).toBeNull();
  });
});

describe("Sidebar Today's count", () => {
  function withBreakdownAt(centre: string | null) {
    const held = ["todays_count.breakdown"];
    useCurrentUser.mockReturnValue({
      user: {
        roles: ["CUSTOM_COUNT"],
        database_centre_id: "c-db",
        is_national: false,
        national_permissions: [],
        permissions_by_centre: centre ? { [centre]: held } : {},
      },
      isTourOnly: false,
      can: (permission: string | string[]) =>
        centre !== null &&
        [permission].flat().some((item) => held.includes(item)),
      canInCentre: (permission: string | string[], centreId: string | null) =>
        centreId === centre &&
        [permission].flat().some((item) => held.includes(item)),
      hasRole: () => false,
      fullName: "Count User",
      highestRoleLabel: null,
    });
  }

  beforeEach(() => {
    pathname = "/todays_count";
  });
  afterEach(cleanup);

  it("shows the item with the breakdown on the database centre", () => {
    withBreakdownAt("c-db");
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    const link = screen.getByRole("link", { name: /Today's count/ });
    expect(link.getAttribute("href")).toBe("/todays_count");
  });

  it("hides the item when the breakdown is held at another centre only", () => {
    withBreakdownAt("c-other");
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(screen.queryByRole("link", { name: /Today's count/ })).toBeNull();
  });
});
