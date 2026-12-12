import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SevaAssignmentRow } from "@/lib/api-types";
import SevaAssignmentsPage from "./page";

const rows: SevaAssignmentRow[] = [
  {
    id: "seva-1",
    sevadar_id: "sevadar-1",
    sevadar_ref: "SVD-SYD-000001",
    simsv1_sevadar_id: 101,
    card_id: "21001",
    first_name: "Asha",
    last_name: "Alpha",
    mobile: "0400 111 222",
    photo_url: null,
    centre_id: "centre-1",
    centre_name: "Sydney",
    seva_area_id: "leaf-1",
    category: "Property",
    area: "Kitchen",
    sub_area: "Dishwash",
    role: "SEVADAR",
    status: "ACTIVE",
    start_date: "2024-01-10",
    end_date: null,
    event_id: "event-1",
    event_name: "Weekly",
    comments: "Weekend lead",
  },
  {
    id: "seva-2",
    sevadar_id: "sevadar-2",
    sevadar_ref: "SVD-SYD-000002",
    simsv1_sevadar_id: 102,
    card_id: null,
    first_name: "Beta",
    last_name: "Closed",
    mobile: null,
    photo_url: null,
    centre_id: "centre-1",
    centre_name: "Sydney",
    seva_area_id: "leaf-1",
    category: "Property",
    area: "Kitchen",
    sub_area: "Dishwash",
    role: "HEAD_SEVADAR",
    status: "CLOSED",
    start_date: "2023-06-01",
    end_date: "2024-01-01",
    event_id: "event-1",
    event_name: "Weekly",
    comments: null,
  },
];

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { name: "Sydney", timezone: "Australia/Sydney" },
    centreId: "centre-1",
    isAllCentres: false,
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    can: () => true,
    isLoading: false,
  }),
}));

vi.mock("@/lib/seva-assignments-api", () => ({
  SEVA_ASSIGNMENTS_KEY: "seva-assignments",
  useSevaAssignments: () => ({
    data: { total: rows.length, items: rows },
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
  }),
  bulkFinishSeva: vi.fn(async () => []),
}));

vi.mock("@/lib/allocation-api", () => ({
  useReportEvents: () => ({
    data: [{ id: "event-1", name: "Weekly", event_type_id: "et-1" }],
  }),
}));

vi.mock("@/lib/areas-api", () => ({
  useSevaAreaFullTree: () => ({
    data: [
      {
        id: "cat-1",
        name: "Property",
        event_type_id: "et-1",
        children: [
          { id: "area-1", name: "Kitchen", children: [] },
          { id: "reg-1", name: "Attendance Register", children: [] },
        ],
      },
    ],
  }),
}));

vi.mock("@/lib/people-api", () => ({
  downloadSevaAssignmentListCsv: vi.fn(async () => {}),
}));

vi.mock("@/lib/with-totp-step-up", () => ({
  withTotpStepUp: (fn: () => Promise<unknown>) => fn(),
}));

vi.mock("@/components/sevadars/bulk-assign-dialog", () => ({
  BulkAssignDialog: ({
    open,
    initialSevadars,
  }: {
    open: boolean;
    initialSevadars?: { id: string; label: string }[];
  }) =>
    open ? (
      <div data-testid="bulk-assign-dialog">
        {(initialSevadars ?? []).map((s) => s.id).join(",")}
      </div>
    ) : null,
}));
vi.mock("@/components/sevadars/seva-dialog", () => ({
  SevaDialog: () => null,
}));
vi.mock("@/components/sevadars/finish-seva-dialog", () => ({
  FinishSevaDialog: () => null,
}));
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

afterEach(() => cleanup());

function renderPage() {
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <SevaAssignmentsPage />
    </QueryClientProvider>,
  );
}

describe("SevaAssignmentsPage", () => {
  it("shows assignments as the current view and links back to the directory", () => {
    renderPage();
    const nav = within(
      screen.getByRole("navigation", { name: "Sevadars views" }),
    );
    expect(nav.getByRole("link", { name: "Seva assignments" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(nav.getByRole("link", { name: "Sevadars" })).toHaveAttribute(
      "href",
      "/sevadars",
    );
  });

  it("renders the legacy changelist columns and rows", () => {
    renderPage();

    for (const heading of [
      "Sevadar",
      "Event",
      "Category",
      "Area",
      "Sub-area",
      "Role",
      "Status",
      "Start",
      "End",
      "Comments",
    ]) {
      expect(
        screen.getByRole("columnheader", { name: heading }),
      ).toBeInTheDocument();
    }
    expect(screen.getByText("Asha Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta Closed")).toBeInTheDocument();
    expect(screen.getAllByText("Dishwash")).toHaveLength(2);
    expect(screen.getByText("Weekend lead")).toBeInTheDocument();
    expect(screen.getByText("2 results")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Assign seva/ }),
    ).toBeInTheDocument();
    // Attendance Register is hidden product-wide; not even a filter option.
    const areaSelect = screen.getByLabelText("Seva area");
    expect(
      within(areaSelect).queryByRole("option", {
        name: "Attendance Register",
      }),
    ).not.toBeInTheDocument();
  });

  it("shows selection actions and counts only active rows for bulk finish", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByLabelText("Select Asha Alpha"));
    await user.click(screen.getByLabelText("Select Beta Closed"));

    expect(screen.getByText("2 selected")).toBeInTheDocument();
    // Export is via the page-level Download CSV button, not the selection bar.
    expect(
      screen.queryByRole("button", { name: /Export selected CSV/ }),
    ).not.toBeInTheDocument();
    // Only the ACTIVE row can be finished.
    expect(
      screen.getByRole("button", { name: /Finish selected \(1 active\)/ }),
    ).toBeEnabled();
  });

  it("hands the ticked rows' sevadars to the assign dialog", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByLabelText("Select Asha Alpha"));
    await user.click(screen.getByLabelText("Select Beta Closed"));

    // The (single) Assign seva button assigns to the ticked sevadars.
    await user.click(screen.getByRole("button", { name: "Assign seva" }));
    expect(screen.getByTestId("bulk-assign-dialog")).toHaveTextContent(
      "sevadar-1,sevadar-2",
    );
  });

  it("clears the selection from the action bar", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByLabelText("Select Asha Alpha"));
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByText("1 selected")).not.toBeInTheDocument();
  });
});
