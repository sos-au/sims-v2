import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthGate } from "./auth-gate";

const replace = vi.fn();
const pathname = vi.hoisted(() => ({ value: "/" }));
const me = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));

vi.mock("next/navigation", () => ({
  usePathname: () => pathname.value,
  useRouter: () => ({ replace }),
}));
vi.mock("@/lib/api", () => ({ setCsrfToken: vi.fn() }));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => me.value,
}));

function setUser(isQrOnly: boolean) {
  me.value = {
    isLoading: false,
    isError: false,
    hasNoAccess: false,
    fullName: "Q",
    can: () => false,
    isQrOnly,
  };
}

describe("AuthGate QR-only redirect", () => {
  beforeEach(() => replace.mockReset());
  afterEach(cleanup);

  it.each(["/", "/sevadars"])("redirects %s to /check-in", (path) => {
    pathname.value = path;
    setUser(true);
    render(
      <AuthGate>
        <p>secret page</p>
      </AuthGate>,
    );
    expect(replace).toHaveBeenCalledWith("/check-in");
    expect(screen.getByText("Opening your workspace…")).toBeVisible();
    expect(screen.queryByText("secret page")).not.toBeInTheDocument();
  });

  it("lets QR-only users stay on /check-in", () => {
    pathname.value = "/check-in";
    setUser(true);
    render(
      <AuthGate>
        <p>scanner</p>
      </AuthGate>,
    );
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByText("scanner")).toBeVisible();
  });

  it("does not redirect other users", () => {
    pathname.value = "/sevadars";
    setUser(false);
    render(
      <AuthGate>
        <p>list</p>
      </AuthGate>,
    );
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByText("list")).toBeVisible();
  });
});
