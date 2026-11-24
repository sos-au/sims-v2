import * as React from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SevaAreaNode } from "@/lib/api-types";
import AllocationDemandPage from "./page";
import AllocationReportPage from "../reports/allocation/page";

const useSevaAreaFullTree = vi.fn();
const report = vi.fn();
const demands = vi.fn();
const can = vi.fn();

vi.mock("@/lib/areas-api", () => ({
  useSevaAreaFullTree: (...args: unknown[]) => useSevaAreaFullTree(...args),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "mel", name: "Melbourne" },
    centreId: "mel",
    isAllCentres: false,
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ can, isLoading: false }),
}));

vi.mock("@/lib/allocation-api", () => ({
  useReportEvents: () => ({
    data: [
      {
        id: "event-mel",
        centre_id: "mel",
        event_type_id: "et-mt",
        name: "Master Tour Melbourne 2026",
        is_active: true,
      },
      {
        id: "event-hba",
        centre_id: "hba",
        event_type_id: "et-mt",
        name: "Hobart Satsang",
        is_active: true,
      },
    ],
  }),
  useSevaDemandList: () => demands(),
  useCreateSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useSoftDeleteSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useAllocationReport: (...args: unknown[]) => report(...args),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/icon", () => ({ Icon: () => null }));

function areaNode(
  overrides: Partial<SevaAreaNode> & Pick<SevaAreaNode, "id" | "name">,
): SevaAreaNode {
  return {
    code: overrides.id,
    depth: 0,
    event_type_id: "et-mt",
    is_active: true,
    parent_id: null,
    parent_centre_id: "mel",
    sort_order: 0,
    children: [],
    ...overrides,
  };
}

/** A catalogue with one depth-1 leaf, named after the centre that owns it. */
function catalogue(centre: string): SevaAreaNode[] {
  return [
    areaNode({
      id: `cat-${centre}`,
      name: "Master Tour",
      depth: 0,
      parent_centre_id: centre,
      children: [
        areaNode({
          id: `leaf-${centre}`,
          name: `${centre} Langar`,
          depth: 1,
          parent_id: `cat-${centre}`,
          parent_centre_id: centre,
        }),
      ],
    }),
  ];
}

const eventSelect = () =>
  screen.getByText("Event").closest("label")!.querySelector("select")!;

const areaSelect = () =>
  screen.getByText("Sub-area").closest("label")!.querySelector("select")!;

/** The create form sits behind a toggle. */
async function openForm(user: ReturnType<typeof userEvent.setup>) {
  await user.click(
    screen.getByRole("button", { name: /add allocation demand/i }),
  );
}

const areaOptionText = () =>
  Array.from(areaSelect().options).map((o) => o.text);

beforeEach(() => {
  can.mockReset().mockReturnValue(true);
  demands.mockReset().mockReturnValue({ data: [] });
  report.mockReset().mockReturnValue({ data: { rows: [] } });
  useSevaAreaFullTree.mockReset();
  // Unscoped call -> every catalogue (used only to label existing rows).
  // Scoped call -> that centre's catalogue, as the backend resolves it.
  useSevaAreaFullTree.mockImplementation(
    (_eventType?: string, centreId?: string | null) => {
      if (centreId === undefined) {
        return { data: [...catalogue("mel"), ...catalogue("syd")] };
      }
      if (!centreId) return { data: [] };
      // hba is a satellite of mel, so the backend answers with mel's catalogue.
      const owner = centreId === "hba" ? "mel" : centreId;
      return { data: catalogue(owner) };
    },
  );
});

const demand = {
  id: "d-1",
  event_id: "event-mel",
  seva_area_id: "leaf-mel",
  sub_area_name: "Langar",
  required_count: 5,
  notes: null,
};
const planned = {
  ...demand,
  demand_id: demand.id,
  event_name: "Master Tour Melbourne 2026",
  allocated: 2,
  variance: -3,
  status: "Short (3)",
  allocation_source: "tour_planner",
};
const live = {
  ...planned,
  demand_id: "d-2",
  event_id: "event-hba",
  event_name: "Hobart Satsang",
  allocated: 0,
  variance: -5,
  status: "Short (5)",
  allocation_source: "operational_seva",
};
const fullReport = {
  rows: [planned, live],
  summary: {
    allocated: 2,
    required_count: 10,
    variance: -8,
    status: "Short (8)",
    row_count: 2,
  },
};

describe("Allocation counts", () => {
  it("uses the exact demand's reported count, basis, variance and status on the planning screen", () => {
    demands.mockReturnValue({
      data: [demand, { ...demand, id: "d-2", event_id: "event-hba" }],
    });
    report.mockReturnValue({ data: fullReport });
    render(<AllocationDemandPage />);
    const [, tour, satsang] = screen.getAllByRole("row");
    expect(
      within(tour).getByRole("cell", { name: "2 Planned placements" }),
    ).toBeVisible();
    expect(within(tour).getByRole("cell", { name: "-3" })).toBeVisible();
    expect(within(tour).getByText("Short (3)")).toBeVisible();
    expect(
      within(satsang).getByRole("cell", { name: "0 Live seva" }),
    ).toBeVisible();
    expect(within(satsang).getByText("Short (5)")).toBeVisible();
  });
  it("does not reuse counts from a retired demand with the same event and area", () => {
    demands.mockReturnValue({ data: [{ ...demand, id: "replacement" }] });
    report.mockReturnValue({ data: fullReport });
    render(<AllocationDemandPage />);
    expect(screen.getByText("Not in report")).toBeVisible();
    expect(
      screen.queryByText(/short|met|planned placements|live seva/i),
    ).toBeNull();
  });
  it("keeps demand visible without inventing counts during load, failure or loss of permission", () => {
    demands.mockReturnValue({ data: [demand] });
    report.mockReturnValue({ isLoading: true });
    const view = render(<AllocationDemandPage />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Loading allocation counts",
    );
    expect(screen.queryByText(/short \(/i)).toBeNull();
    const retry = vi.fn();
    report.mockReturnValue({ isError: true, data: fullReport, refetch: retry });
    view.rerender(<AllocationDemandPage />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not load allocation counts",
    );
    fireEvent.click(screen.getByRole("button", { name: "Retry report" }));
    expect(retry).toHaveBeenCalledOnce();
    expect(screen.queryByText("Planned placements")).toBeNull();
    can.mockImplementation((p: string) => p !== "reports.allocation.read");
    report.mockReturnValue({ data: fullReport });
    view.rerender(<AllocationDemandPage />);
    expect(report.mock.lastCall?.[1]).toBe(false);
    expect(screen.getByRole("note")).toHaveTextContent("require report access");
    expect(screen.getByRole("cell", { name: "Langar" })).toBeVisible();
    expect(screen.queryByText("Planned placements")).toBeNull();
    expect(screen.queryByText(/short \(/i)).toBeNull();
  });
  it("labels both bases in the report and displays the server summary, even when text search narrows the list", () => {
    report.mockReturnValue({ data: fullReport });
    render(<AllocationReportPage />);
    expect(
      screen.getByRole("cell", { name: "2 Planned placements" }),
    ).toBeVisible();
    expect(screen.getByRole("cell", { name: "0 Live seva" })).toBeVisible();
    expect(screen.getByText("Short (8)")).toBeVisible();
    fireEvent.change(screen.getByPlaceholderText("Search event or area…"), {
      target: { value: "nothing" },
    });
    expect(
      screen.getByText("No event or area matches your search."),
    ).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("Short (8)")).toBeVisible();
  });
  it("never shows summary metrics or restricted rows for an unavailable report", () => {
    report.mockReturnValue({ isLoading: true });
    const view = render(<AllocationReportPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading report");
    expect(screen.queryByText(/0 results/i)).toBeNull();
    report.mockReturnValue({ isError: true, data: fullReport });
    view.rerender(<AllocationReportPage />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not load report",
    );
    expect(screen.queryByText("Total allocated")).toBeNull();
    expect(screen.queryByText("Planned placements")).toBeNull();
    can.mockReturnValue(false);
    report.mockReturnValue({ data: fullReport });
    view.rerender(<AllocationReportPage />);
    expect(report.mock.lastCall?.[1]).toBe(false);
    expect(screen.getByText("reports.allocation.read")).toBeVisible();
    expect(screen.queryByText("Planned placements")).toBeNull();
  });
  it("reports only live seva for a master tour when that is the basis returned for the viewer", () => {
    report.mockReturnValue({
      data: {
        rows: [
          {
            ...planned,
            allocated: 1,
            variance: -4,
            status: "Short (4)",
            allocation_source: "operational_seva",
          },
        ],
        summary: {
          allocated: 1,
          required_count: 5,
          variance: -4,
          status: "Short (4)",
          row_count: 1,
        },
      },
    });
    render(<AllocationReportPage />);
    expect(screen.getByRole("cell", { name: "1 Live seva" })).toBeVisible();
    expect(
      screen.queryByText(/planned placements|tour eoi planner/i),
    ).toBeNull();
  });
  it("does not represent an empty report as Met", () => {
    report.mockReturnValue({
      data: {
        rows: [],
        summary: {
          required_count: 0,
          allocated: 0,
          variance: 0,
          status: "Met",
          row_count: 0,
        },
      },
    });
    render(<AllocationReportPage />);
    expect(
      screen.getByText("No active demand rows for the current filters."),
    ).toBeVisible();
    expect(screen.queryByText("Met")).toBeNull();
  });
});

afterEach(() => cleanup());

describe("Allocation demand seva area picker", () => {
  it("offers nothing until an event is chosen", async () => {
    const user = userEvent.setup({ delay: null });
    render(<AllocationDemandPage />);
    await openForm(user);

    expect(areaOptionText().filter((t) => t.includes("Langar"))).toEqual([]);
  });

  it("offers only the catalogue of the chosen event's centre", async () => {
    const user = userEvent.setup({ delay: null });
    render(<AllocationDemandPage />);
    await openForm(user);

    await user.selectOptions(eventSelect(), "event-mel");

    const offered = areaOptionText().filter((t) => t.includes("Langar"));
    expect(offered.some((t) => t.includes("mel"))).toBe(true);
    expect(offered.some((t) => t.includes("syd"))).toBe(false);
  });

  it("asks for the event's own centre so a satellite gets its parent catalogue", async () => {
    const user = userEvent.setup({ delay: null });
    render(<AllocationDemandPage />);
    await openForm(user);

    await user.selectOptions(eventSelect(), "event-hba");

    expect(useSevaAreaFullTree).toHaveBeenCalledWith(undefined, "hba");
    expect(areaOptionText().filter((t) => t.includes("Langar"))).toEqual([
      "Master Tour · mel Langar",
    ]);
  });
});
