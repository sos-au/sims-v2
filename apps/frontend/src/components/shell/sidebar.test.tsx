import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Sidebar } from "./sidebar";

const useCurrentUser = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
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
  afterEach(cleanup);

  beforeEach(() => {
    useCurrentUser.mockReset();
  });

  it("shows Tour EOIs only with the national admin role and read permission", () => {
    signedIn(["tour_eoi.read"], ["NATIONAL_ADMIN"]);
    const { unmount } = render(
      <Sidebar collapsed={false} onToggle={vi.fn()} />,
    );
    expect(screen.getByRole("link", { name: /Tour EOIs/ })).toBeVisible();
    unmount();

    signedIn(["tour_eoi.read"], ["CENTRE_ADMIN"]);
    const centreAdmin = render(
      <Sidebar collapsed={false} onToggle={vi.fn()} />,
    );
    expect(
      screen.queryByRole("link", { name: /Tour EOIs/ }),
    ).not.toBeInTheDocument();
    centreAdmin.unmount();

    signedIn([], ["NATIONAL_ADMIN"]);
    render(<Sidebar collapsed={false} onToggle={vi.fn()} />);
    expect(
      screen.queryByRole("link", { name: /Tour EOIs/ }),
    ).not.toBeInTheDocument();
  });
});
