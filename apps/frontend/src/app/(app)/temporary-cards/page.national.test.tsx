import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TemporaryCardsPage from "./page";

const SETUP_TEXT =
  "Temporary cards are not available: this database's centre is not set. Ask the system administrator to set it.";

// The codes come only from a national role: no centre grants at all.
let me: Record<string, unknown> = {};

vi.mock("@/lib/api", () => ({
  default: { get: async () => ({ data: me }) },
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centres: [{ id: "c-db", name: "Database Centre" }],
  }),
}));

vi.mock("@/lib/temporary-subjects-api", () => ({
  useTemporarySubjects: () => ({
    data: { items: [{ id: "s1", first_name: "Gate", last_name: "Visitor" }] },
  }),
  useIssueTemporaryCard: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useTransitionTemporaryCard: () => ({ mutate: vi.fn(), isPending: false }),
}));

function nationalUser(databaseCentreId: string | null) {
  return {
    id: "u1",
    username: "national",
    is_national: true,
    roles: ["NATIONAL_ADMIN"],
    permissions: ["temporary_profile.read", "temporary_profile.write"],
    national_permissions: ["temporary_profile.read", "temporary_profile.write"],
    permissions_by_centre: {},
    centre_ids: [],
    database_centre_id: databaseCentreId,
    database_centre_timezone: "Australia/Melbourne",
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <TemporaryCardsPage />
    </QueryClientProvider>,
  );
}

afterEach(cleanup);

describe("Temporary cards page for a national-only code holder", () => {
  it("shows the set-up message when the database centre is not set", async () => {
    me = nationalUser(null);
    renderPage();
    expect((await screen.findByRole("alert")).textContent).toBe(SETUP_TEXT);
    expect(screen.queryByText("Page not found")).toBeNull();
  });

  it("shows the list at the database centre", async () => {
    me = nationalUser("c-db");
    renderPage();
    expect(
      await screen.findByRole("heading", { name: "Temporary cards" }),
    ).toBeTruthy();
    expect(screen.getByText("Gate Visitor")).toBeTruthy();
    expect(screen.queryByText("Page not found")).toBeNull();
  });
});
