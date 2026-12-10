import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardView } from "@/components/reports/dashboard-view";
import type { DashboardWithCards } from "@/lib/reports-dashboard-api";

afterEach(() => {
  cleanup();
  mocks.granted = null;
  mocks.download.mockReset();
});

const query = {
  id: "q1",
  name: "Active sevadars by seva area",
  description: "Head count of active sevadars",
  sql: "SELECT 1",
  created_by: "u1",
  created_by_name: "demo",
  updated_by: "u1",
  updated_by_name: "demo",
  created_at: "2026-09-01T00:00:00Z",
  updated_at: "2026-09-20T00:00:00Z",
  used_on: [],
};

const dashboard: DashboardWithCards = {
  id: "d1",
  name: "Centre overview",
  description: "Weekly look at attendance",
  created_by: "u1",
  created_by_name: "demo",
  created_at: "2026-09-02T00:00:00Z",
  card_count: 2,
  card_names: [query.name, query.name],
  cards: [],
  tabs: [
    {
      id: "t1",
      dashboard_id: "d1",
      name: "Coverage",
      position: 0,
      cards: [
        {
          id: "c1",
          dashboard_id: "d1",
          tab_id: "t1",
          saved_query_id: "q1",
          position: 0,
          chart_type: "bar",
          chart_config: null,
          saved_query: query,
        },
        {
          id: "c2",
          dashboard_id: "d1",
          tab_id: "t1",
          saved_query_id: "q1",
          position: 1,
          chart_type: "table",
          chart_config: null,
          saved_query: query,
        },
      ],
    },
    {
      id: "t2",
      dashboard_id: "d1",
      name: "WWCC expiry",
      position: 1,
      cards: [
        {
          id: "c3",
          dashboard_id: "d1",
          tab_id: "t2",
          saved_query_id: "q1",
          position: 0,
          chart_type: "pie",
          chart_config: null,
          saved_query: query,
        },
      ],
    },
  ],
};
dashboard.cards = dashboard.tabs.flatMap((t) => t.cards);

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centre: { name: "Melbourne" } }),
}));

const mocks = vi.hoisted(() => ({
  granted: null as Set<string> | null,
  download: vi.fn(),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    can: (permission: string) =>
      mocks.granted === null || mocks.granted.has(permission),
    isLoading: false,
  }),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("@/lib/reports-dashboard-api", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/lib/reports-dashboard-api")>();
  const mutation = { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false };
  return {
    ...actual,
    downloadCustomReportCsv: mocks.download,
    useDashboard: () => ({ data: dashboard, isLoading: false }),
    useSavedQueries: () => ({ data: [query], isLoading: false }),
    useRunSavedQuery: () => ({
      mutateAsync: vi.fn().mockResolvedValue({
        columns: ["area", "n"],
        rows: [["Langar", 64]],
        row_count: 1,
        truncated: false,
      }),
      mutate: vi.fn(),
      isPending: false,
    }),
    useAddCard: () => mutation,
    useRemoveCard: () => mutation,
    useUpdateCard: () => mutation,
    useUpdateTab: () => mutation,
    useUpdateDashboard: () => mutation,
    useDeleteDashboard: () => mutation,
  };
});

describe("DashboardView (1a)", () => {
  it("renders the tab bar with a count pill and the active tab's cards", async () => {
    render(<DashboardView dashboardId="d1" />);
    const coverage = screen.getByRole("tab", { name: /Coverage/ });
    expect(coverage).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("2")).toBeInTheDocument(); // count pill
    expect(
      await screen.findAllByText("Active sevadars by seva area"),
    ).toHaveLength(2);
    expect(await screen.findByText("n by area")).toBeInTheDocument();
    expect(screen.getByText(/2 tabs · 3 cards/)).toBeInTheDocument();
  });

  it("switches tabs with click and arrow keys", async () => {
    const user = userEvent.setup();
    render(<DashboardView dashboardId="d1" />);
    const wwcc = screen.getByRole("tab", { name: /WWCC expiry/ });
    await user.click(wwcc);
    expect(wwcc).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: /Coverage/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("shows tab editing controls in edit mode", async () => {
    const user = userEvent.setup();
    render(<DashboardView dashboardId="d1" />);
    await user.click(screen.getByRole("button", { name: "Edit dashboard" }));
    expect(screen.getByLabelText("Dashboard name")).toHaveValue(
      "Centre overview",
    );
    expect(screen.getByLabelText("Tab name")).toHaveValue("Coverage");
    expect(
      screen.getByText("Cards on the same tab sit side by side."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Done" })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Delete dashboard" }),
    ).toBeInTheDocument();
  });

  it("shows Export and Edit query only with their own permissions", async () => {
    mocks.granted = new Set(["reports.dashboard.read"]);
    const { unmount } = render(<DashboardView dashboardId="d1" />);
    await screen.findAllByText("Active sevadars by seva area");
    expect(screen.queryByRole("button", { name: "Export" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Edit query" })).toBeNull();
    unmount();

    mocks.granted = new Set([
      "reports.dashboard.read",
      "reports.custom_report.write",
    ]);
    const second = render(<DashboardView dashboardId="d1" />);
    await screen.findAllByText("Active sevadars by seva area");
    expect(screen.queryByRole("button", { name: "Export" })).toBeNull();
    expect(screen.getAllByRole("link", { name: "Edit query" })).toHaveLength(2);
    second.unmount();
  });

  it("exports the card's report as CSV for users with the export permission", async () => {
    const user = userEvent.setup();
    mocks.granted = new Set([
      "reports.dashboard.read",
      "reports.custom_report.export",
    ]);
    mocks.download.mockResolvedValue(undefined);
    render(<DashboardView dashboardId="d1" />);
    const buttons = await screen.findAllByRole("button", { name: "Export" });
    expect(screen.queryByRole("link", { name: "Edit query" })).toBeNull();
    await user.click(buttons[0]);
    expect(mocks.download).toHaveBeenCalledWith("q1");
  });
});
