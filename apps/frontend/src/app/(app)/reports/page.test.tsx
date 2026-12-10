import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import ReportsHubPage from "./page";
import type { Dashboard, SavedQuery } from "@/lib/reports-dashboard-api";

const nav = vi.hoisted(() => ({
  tab: null as string | null,
  push: vi.fn(),
  replace: vi.fn(),
}));

const mutations = vi.hoisted(() => ({
  deleteQuery: vi.fn(),
  createDashboard: vi.fn(),
}));

const dashboards: Dashboard[] = [
  {
    id: "d1",
    name: "Centre overview",
    description: null,
    created_by: "u1",
    created_by_name: "demo",
    created_at: "2026-09-02T00:00:00Z",
    card_count: 2,
    card_names: ["Attendance by month", "Active sevadars by seva area"],
  },
];

const queries: SavedQuery[] = [
  {
    id: "q1",
    name: "Attendance by month",
    description: "Distinct check-ins per month",
    sql: "SELECT 1",
    created_by: "u1",
    created_by_name: "demo",
    updated_by: "u1",
    updated_by_name: "demo",
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-20T00:00:00Z",
    used_on: [
      {
        dashboard_id: "d1",
        dashboard_name: "Centre overview",
        chart_type: "bar",
      },
    ],
  },
  {
    id: "q2",
    name: "Unused query",
    description: null,
    sql: "SELECT 2",
    created_by: "u1",
    created_by_name: "demo",
    updated_by: null,
    updated_by_name: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-21T00:00:00Z",
    used_on: [],
  },
];

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: nav.push, replace: nav.replace }),
  useSearchParams: () => new URLSearchParams(nav.tab ? `tab=${nav.tab}` : ""),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centre: { name: "Melbourne" } }),
}));

const access = vi.hoisted(() => ({ granted: null as Set<string> | null }));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    can: (permission: string) =>
      access.granted === null || access.granted.has(permission),
    isLoading: false,
  }),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("@/lib/reports-dashboard-api", () => ({
  useDashboards: () => ({ data: dashboards, isLoading: false }),
  useSavedQueries: () => ({ data: queries, isLoading: false }),
  useCreateDashboard: () => ({
    mutate: mutations.createDashboard,
    isPending: false,
  }),
  useDeleteSavedQuery: () => ({
    mutate: mutations.deleteQuery,
    isPending: false,
  }),
}));

describe("ReportsHubPage (1a workbench)", () => {
  it("shows the dashboards tab by default with counts and card names", () => {
    nav.tab = null;
    render(<ReportsHubPage />);
    expect(screen.getByRole("tab", { name: "Dashboards 1" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      screen.getByRole("tab", { name: "Saved queries 2" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Centre overview")).toBeInTheDocument();
    expect(
      screen.getByText("Attendance by month · Active sevadars by seva area"),
    ).toBeInTheDocument();
  });

  it("opens a dashboard when its row is clicked", async () => {
    nav.tab = null;
    const user = userEvent.setup();
    render(<ReportsHubPage />);
    await user.click(screen.getByText("Centre overview"));
    expect(nav.push).toHaveBeenCalledWith("/reports/dashboards/d1");
  });

  it("lists saved queries with usage and an unused state", () => {
    nav.tab = "queries";
    render(<ReportsHubPage />);
    expect(screen.getByText("Attendance by month")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Centre overview" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Not on a dashboard")).toBeInTheDocument();
  });

  it("filters queries by search and reports no matches", async () => {
    nav.tab = "queries";
    const user = userEvent.setup();
    render(<ReportsHubPage />);
    const search = screen.getByLabelText("Search saved queries");
    await user.type(search, "unused");
    expect(screen.getByText("Unused query")).toBeInTheDocument();
    expect(
      screen.queryByText("Distinct check-ins per month"),
    ).not.toBeInTheDocument();
    await user.clear(search);
    await user.type(search, "zzz");
    expect(
      screen.getByText("No saved queries match “zzz”."),
    ).toBeInTheDocument();
  });

  it("confirms query deletion listing affected dashboards", async () => {
    nav.tab = "queries";
    const user = userEvent.setup();
    render(<ReportsHubPage />);
    await user.click(
      screen.getByRole("button", { name: "Delete Attendance by month" }),
    );
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(
      screen.getByText(/Its cards will also be removed from: Centre overview/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(mutations.deleteQuery).toHaveBeenCalledWith(
      "q1",
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it("switches tabs through the URL", async () => {
    nav.tab = null;
    const user = userEvent.setup();
    render(<ReportsHubPage />);
    await user.click(screen.getByRole("tab", { name: "Saved queries 2" }));
    expect(nav.replace).toHaveBeenCalledWith("/reports?tab=queries", {
      scroll: false,
    });
  });

  it("hides saved queries and their actions from a dashboard-only reader", () => {
    access.granted = new Set(["reports.dashboard.read"]);
    nav.tab = "queries"; // ignored: the user cannot read custom reports
    render(<ReportsHubPage />);
    expect(screen.queryByRole("tab", { name: /Saved queries/ })).toBeNull();
    expect(
      screen.getByRole("tab", { name: "Dashboards 1" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /New query/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /New dashboard/ })).toBeNull();
    access.granted = null;
  });

  it("splits query edit from query delete", () => {
    access.granted = new Set([
      "reports.dashboard.read",
      "reports.custom_report.read",
      "reports.custom_report.delete",
    ]);
    nav.tab = "queries";
    render(<ReportsHubPage />);
    expect(screen.queryByRole("link", { name: /Edit/ })).toBeNull();
    expect(
      screen.getByRole("button", { name: "Delete Attendance by month" }),
    ).toBeInTheDocument();
    access.granted = null;
  });
});
