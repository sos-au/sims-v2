import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AuthGate } from "./auth-gate";

const session = vi.hoisted(() => ({
  path: "",
  tourOnly: true,
  router: { replace: vi.fn() },
}));
vi.mock("next/navigation", () => ({
  useRouter: () => session.router,
  usePathname: () => session.path,
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isTourOnly: session.tourOnly,
    can: (code: string) => code === "tour_eoi.read",
  }),
}));
vi.mock("@/lib/hooks/use-import-can", () => ({
  useImportCan: () => () => false,
}));
afterEach(() => {
  cleanup();
  session.router.replace.mockReset();
  session.tourOnly = true;
});

it.each(["/sangat", "/allocation", "/settings", "/sevadars/123", "/reports"])(
  "does not mount %s for a tour-only user",
  (path) => {
    session.path = path;
    const page = vi.fn(() => <p>Module content</p>);
    const Page = page;
    render(
      <AuthGate>
        <Page />
      </AuthGate>,
    );
    expect(page).not.toHaveBeenCalled();
    expect(session.router.replace).toHaveBeenCalledWith("/tour-eoi");
  },
);
it("admits a tour event, and preserves other roles on a mixed account", () => {
  session.path = "/tour-eoi/allocation/sydney/event-1";
  const view = render(
    <AuthGate>
      <p>Tour page</p>
    </AuthGate>,
  );
  expect(screen.getByText("Tour page")).toBeVisible();
  session.tourOnly = false;
  session.path = "/sevadars/123";
  view.rerender(
    <AuthGate>
      <p>Permitted profile</p>
    </AuthGate>,
  );
  expect(screen.getByText("Permitted profile")).toBeVisible();
  expect(session.router.replace).not.toHaveBeenCalled();
});
