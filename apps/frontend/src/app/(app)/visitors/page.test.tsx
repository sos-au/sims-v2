import type { ReactNode } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setDisplayTimeZone } from "@/lib/utils";
import InterstateSevadarsPage from "./page";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "perth", name: "Perth", timezone: "Australia/Perth" },
    centreId: "perth",
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ canInCentre: () => false }),
}));

vi.mock("@/lib/hosted-guests-api", () => ({
  useEndHostedGuest: () => ({ isPending: false, mutateAsync: vi.fn() }),
  useImportHostedGuest: () => ({ isPending: false, mutate: vi.fn() }),
  useHostedGuests: () => ({
    isLoading: false,
    isError: false,
    error: null,
    data: {
      items: [
        {
          id: "g1",
          local_sevadar_id: "s1",
          ops_centre_id: "perth",
          home_sevadar_id: "h1",
          home_centre_code: "SYD",
          home_centre_name: "Sydney",
          status: "ENDED",
          valid_from: "2026-08-02T14:30:00Z",
          valid_to: "2026-08-09T14:30:00Z",
          handoff_id: "ho1",
          display_name: "Asha Patel",
        },
      ],
    },
  }),
}));

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));
afterEach(() => {
  cleanup();
  setDisplayTimeZone(null);
});

describe("Interstate Sevadars dates", () => {
  it("shows start and end dates in the database centre zone, not the selected centre's", () => {
    render(<InterstateSevadarsPage />);
    expect(screen.getByText("03 Aug 2026")).toBeVisible();
    expect(screen.getByText("10 Aug 2026")).toBeVisible();
  });
});
