import * as React from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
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
const createDemand = vi.fn();
const demandPeople = vi.fn();
const removePerson = vi.fn();
const changePlan = vi.fn();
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
  useCreateSevaDemand: () => ({ mutateAsync: createDemand, isPending: false }),
  useUpdateSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useSoftDeleteSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useAllocationReport: (...args: unknown[]) => report(...args),
  useAllocationDemandPeople: (...args: unknown[]) => demandPeople(...args),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/icon", () => ({ Icon: () => null }));
vi.mock("@/lib/tour-allocation-api", () => ({
  useChangeTourAllocation: (...args: unknown[]) => changePlan(...args),
}));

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

const formSelect = (label: string) =>
  screen
    .getByText(label, { selector: "label > span" })
    .closest("label")!
    .querySelector("select")!;
const eventSelect = () => formSelect("Event");
const categorySelect = () => formSelect("Category");
const areaSelect = () => formSelect("Area");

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
  demandPeople.mockReset();
  removePerson.mockReset().mockResolvedValue(undefined);
  changePlan
    .mockReset()
    .mockReturnValue({ mutateAsync: removePerson, isPending: false });
  createDemand.mockReset().mockResolvedValue({});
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

const draftPerson = {
  display_name: "Example Volunteer",
  centre_name: "Melbourne",
  role: "SEVADAR",
  removal: {
    host: "melbourne",
    assignment_id: "example-assignment",
    version: 7,
  },
};
function singleDraft() {
  demands.mockReturnValue({ data: [demand] });
  report.mockReturnValue({
    data: { rows: [{ ...planned, can_view_people: true, allocated: 1 }] },
  });
  const refetch = vi.fn().mockResolvedValue(undefined);
  demandPeople.mockReturnValue({
    data: {
      allocation_source: "tour_planner",
      people: [draftPerson],
      restricted_count: 0,
    },
    refetch,
  });
  return refetch;
}

describe("Allocation counts", () => {
  it("opens the selected area's people in a dialog, returns keyboard focus and leaves demand editing independent", async () => {
    const user = userEvent.setup();
    demands.mockReturnValue({
      data: [demand, { ...demand, id: "d-2", event_id: "event-hba" }],
    });
    report.mockReturnValue({
      data: {
        rows: [
          { ...planned, can_view_people: true },
          { ...live, can_view_people: true },
        ],
      },
    });
    demandPeople.mockImplementation((id) => ({
      data:
        id === "d-1"
          ? {
              allocation_source: "tour_planner",
              people: [
                {
                  display_name: "Example Person",
                  centre_name: "Melbourne",
                  role: "SEVADAR",
                },
              ],
              restricted_count: 1,
            }
          : {
              allocation_source: "operational_seva",
              people: [{ ...draftPerson, display_name: "Live Example" }],
              restricted_count: 0,
            },
    }));
    render(<AllocationDemandPage />);
    expect(demandPeople).not.toHaveBeenCalled();
    const tour = screen.getByRole("button", {
      name: /2 Planned placements.*Show people allocated to Langar for Master Tour Melbourne 2026/,
    });
    tour.focus();
    await user.keyboard("{Enter}");
    expect(tour).toHaveAttribute("aria-haspopup", "dialog");
    expect(demandPeople).toHaveBeenCalledWith("d-1", "tour_planner");
    const panel = within(await screen.findByRole("dialog", { name: /Langar/ }));
    expect(panel.getByText("Example Person")).toBeVisible();
    expect(panel.queryByRole("button", { name: /remove/i })).toBeNull();
    expect(panel.getByText("Melbourne · Sevadar")).toBeVisible();
    expect(panel.getByText(/details for 1 allocated person/i)).toBeVisible();
    expect(
      panel.getByText(/Master Tour Melbourne 2026.*Planned placements/),
    ).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(tour).toHaveFocus());
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(
      screen.getByRole("button", {
        name: /Show people allocated to Langar for Hobart Satsang/,
      }),
    );
    expect(demandPeople).toHaveBeenCalledWith("d-2", "operational_seva");
    expect(screen.queryByText("Example Person")).toBeNull();
    const livePopup = within(screen.getByRole("dialog"));
    expect(livePopup.getByText("Live Example")).toBeVisible();
    expect(livePopup.queryByRole("button", { name: /remove/i })).toBeNull();
    await user.click(livePopup.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getAllByRole("button", { name: "Edit demand" })[0]);
    expect(screen.getByRole("button", { name: "Save" })).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("finds people by centre in a long allocation list without changing allocations", async () => {
    singleDraft();
    demandPeople.mockReturnValue({
      data: {
        allocation_source: "tour_planner",
        restricted_count: 0,
        people: Array.from({ length: 9 }, (_, i) => ({
          display_name: "Volunteer " + i,
          centre_name: i === 8 ? "Darwin" : "Melbourne",
          role: null,
        })),
      },
    });
    const user = userEvent.setup();
    render(<AllocationDemandPage />);
    await user.click(
      screen.getByRole("button", { name: /Show people allocated/ }),
    );
    const popup = within(await screen.findByRole("dialog"));
    const search = popup.getByRole("searchbox", { name: "Find a person" });
    await user.type(search, "darwin");
    expect(popup.getByText("Volunteer 8")).toBeVisible();
    expect(popup.queryByText("Volunteer 2")).toBeNull();
    await user.type(search, "x");
    await user.click(popup.getByRole("button", { name: "Clear search" }));
    expect(popup.getAllByRole("listitem")).toHaveLength(9);
  });
  it("can cancel a draft removal, then explicitly confirm the selected person without closing an empty area", async () => {
    singleDraft();
    const user = userEvent.setup();
    const view = render(<AllocationDemandPage />);
    const trigger = screen.getByRole("button", {
      name: /Show people allocated/,
    });
    await user.click(trigger);
    const dialog = within(
      await screen.findByRole("dialog", { name: /Langar/ }),
    );
    await user.click(dialog.getByRole("button", { name: /remove/i }));
    expect(removePerson).not.toHaveBeenCalled();
    await user.click(dialog.getByRole("button", { name: /cancel/i }));
    expect(removePerson).not.toHaveBeenCalled();
    expect(dialog.getByText("Example Volunteer")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: /remove/i }));
    await user.click(dialog.getByRole("button", { name: /confirm removal/i }));
    await waitFor(() =>
      expect(removePerson).toHaveBeenCalledExactlyOnceWith({
        action: "bulk-delete",
        body: {
          target_id: "d-1",
          assignments: [{ id: "example-assignment", version: 7 }],
        },
      }),
    );
    expect(changePlan).toHaveBeenCalledWith("melbourne", "event-mel");
    expect(await dialog.findByRole("status")).toHaveTextContent(
      "Removed Example Volunteer from Langar.",
    );
    demandPeople.mockReturnValue({
      data: {
        allocation_source: "tour_planner",
        people: [],
        restricted_count: 0,
      },
      refetch: vi.fn(),
    });
    report.mockReturnValue({
      data: { rows: [{ ...planned, can_view_people: true, allocated: 0 }] },
    });
    view.rerender(<AllocationDemandPage />);
    expect(
      within(screen.getByRole("dialog")).getByText(
        /no one is currently allocated/i,
      ),
    ).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(trigger).toHaveFocus());
  });
  it("keeps the area review open after a stale draft removal without claiming it succeeded", async () => {
    singleDraft();
    removePerson.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          detail: "This allocation changed. Review the latest allocation.",
        },
      },
    });
    const user = userEvent.setup();
    render(<AllocationDemandPage />);
    await user.click(
      screen.getByRole("button", { name: /Show people allocated/ }),
    );
    const dialog = within(
      await screen.findByRole("dialog", { name: /Langar/ }),
    );
    await user.click(dialog.getByRole("button", { name: /remove/i }));
    await user.click(dialog.getByRole("button", { name: /confirm removal/i }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "Could not remove this allocation",
    );
    expect(dialog.queryByText(/Removed Example Volunteer/)).toBeNull();
    expect(dialog.getByText("Example Volunteer")).toBeVisible();
    expect(
      dialog.queryByRole("button", { name: /confirm removal/i }),
    ).toBeNull();
    expect(removePerson).toHaveBeenCalledOnce();
  });
  it("requires a fresh review when the selected allocation changes before confirming", async () => {
    singleDraft();
    const user = userEvent.setup();
    const view = render(<AllocationDemandPage />);
    await user.click(
      screen.getByRole("button", { name: /Show people allocated/ }),
    );
    const dialog = within(
      await screen.findByRole("dialog", { name: /Langar/ }),
    );
    await user.click(
      dialog.getByRole("button", {
        name: "Remove Example Volunteer from Langar",
      }),
    );
    demandPeople.mockReturnValue({
      data: {
        allocation_source: "tour_planner",
        people: [
          { ...draftPerson, removal: { ...draftPerson.removal, version: 8 } },
        ],
        restricted_count: 0,
      },
    });
    view.rerender(<AllocationDemandPage />);
    const submit = dialog.getByRole("button", { name: "Confirm removal" });
    expect(submit).toBeDisabled();
    expect(dialog.getByRole("alert")).toHaveTextContent(
      "This allocation changed",
    );
    await user.click(submit);
    expect(removePerson).not.toHaveBeenCalled();
    await user.click(dialog.getByRole("button", { name: "Cancel" }));
    expect(
      dialog.getByRole("button", {
        name: "Remove Example Volunteer from Langar",
      }),
    ).toBeVisible();
  });
  it("does not expose stale details after a failure or a change to count-only permissions", () => {
    demands.mockReturnValue({ data: [demand] });
    report.mockReturnValue({
      data: { rows: [{ ...planned, can_view_people: true }] },
    });
    const retry = vi.fn();
    demandPeople.mockReturnValue({ isLoading: true, refetch: retry });
    const view = render(<AllocationDemandPage />);
    fireEvent.click(
      screen.getByRole("button", { name: /Show people allocated/ }),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Loading allocated people",
    );
    demandPeople.mockReturnValue({
      isError: true,
      data: {
        allocation_source: "tour_planner",
        people: [{ display_name: "Stale Name" }],
        restricted_count: 0,
      },
      refetch: retry,
    });
    view.rerender(<AllocationDemandPage />);
    expect(screen.queryByText("Stale Name")).toBeNull();
    fireEvent.click(
      within(screen.getByRole("alert")).getByRole("button", {
        name: "Try again",
      }),
    );
    expect(retry).toHaveBeenCalledOnce();
    report.mockReturnValue({
      data: { rows: [{ ...planned, can_view_people: false }] },
    });
    view.rerender(<AllocationDemandPage />);
    expect(
      screen.queryByRole("button", { name: /people allocated/ }),
    ).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      screen.getByRole("cell", { name: "2 Planned placements" }),
    ).toBeVisible();
  });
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
    expect(screen.getByRole("cell", { name: /Langar/ })).toBeVisible();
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
      "mel Langar",
    ]);
  });

  it("groups same-named areas by category and saves the selected leaf ID", async () => {
    const user = userEvent.setup({ delay: null });
    const tree = ["Master Tour", "Property"].map((name) =>
      areaNode({
        id: name,
        name,
        children: [
          areaNode({ id: `${name}-kitchen`, name: "Kitchen", depth: 1 }),
          areaNode({
            id: `${name}-cleaning`,
            name: "Cleaning",
            depth: 1,
            children: [
              areaNode({ id: `${name}-hall`, name: "Hall", depth: 2 }),
            ],
          }),
        ],
      }),
    );
    tree.push(
      areaNode({
        id: "other",
        name: "Different event type",
        event_type_id: "other-type",
        children: [
          areaNode({
            id: "other-leaf",
            name: "Not for this event",
            depth: 1,
            event_type_id: "other-type",
          }),
        ],
      }),
    );
    useSevaAreaFullTree.mockReturnValue({ data: tree });
    render(<AllocationDemandPage />);
    await openForm(user);
    await user.selectOptions(eventSelect(), "event-mel");

    expect(categorySelect().selectedOptions[0].text).toBe("All categories");
    expect(
      within(categorySelect()).queryByRole("option", {
        name: "Different event type",
      }),
    ).not.toBeInTheDocument();
    const groups = within(areaSelect());
    for (const name of ["Master Tour", "Property"]) {
      const group = within(groups.getByRole("group", { name }));
      expect(group.getByRole("option", { name: "Kitchen" })).toHaveValue(
        `${name}-kitchen`,
      );
      expect(
        group.getByRole("option", { name: "Cleaning · Hall" }),
      ).toHaveValue(`${name}-hall`);
    }
    expect(
      groups.queryByRole("option", { name: "Not for this event" }),
    ).not.toBeInTheDocument();

    await user.selectOptions(areaSelect(), "Master Tour-kitchen");
    await user.selectOptions(
      categorySelect(),
      within(categorySelect()).getByRole("option", { name: "Property" }),
    );
    expect(areaSelect()).toHaveValue("");
    expect(
      Array.from(areaSelect().options, (option) => option.value),
    ).not.toContain("Master Tour-kitchen");
    const form = areaSelect().closest("form")!;
    fireEvent.submit(form);
    expect(createDemand).not.toHaveBeenCalled();
    await user.selectOptions(areaSelect(), "Property-kitchen");
    await user.click(within(form).getByRole("button", { name: /add/i }));
    expect(createDemand).toHaveBeenCalledWith(
      expect.objectContaining({
        event_id: "event-mel",
        seva_area_id: "Property-kitchen",
      }),
    );
  });

  it("clears the previous event’s category and area even when the next event shares its catalogue", async () => {
    const user = userEvent.setup({ delay: null });
    render(<AllocationDemandPage />);
    await openForm(user);
    await user.selectOptions(eventSelect(), "event-mel");
    await user.selectOptions(
      categorySelect(),
      within(categorySelect()).getByRole("option", { name: "Master Tour" }),
    );
    await user.selectOptions(areaSelect(), "leaf-mel");
    await user.selectOptions(eventSelect(), "event-hba");
    expect(categorySelect().selectedOptions[0].text).toBe("All categories");
    expect(areaSelect()).toHaveValue("");
    fireEvent.submit(areaSelect().closest("form")!);
    expect(createDemand).not.toHaveBeenCalled();
  });

  it("narrows saved-demand rows and their area filter without changing the add form", async () => {
    const user = userEvent.setup({ delay: null });
    demands.mockReturnValue({
      data: [
        {
          ...demand,
          category_name: "Master Tour",
          sub_area_name: "Parking",
          notes: "Tour staffing",
        },
        {
          ...demand,
          id: "d-2",
          seva_area_id: "garden",
          category_name: "Property",
          sub_area_name: "Gardens",
          notes: "Property staffing",
        },
      ],
    });
    render(<AllocationDemandPage />);
    await openForm(user);
    await user.selectOptions(eventSelect(), "event-mel");
    await user.selectOptions(
      categorySelect(),
      within(categorySelect()).getByRole("option", { name: "Master Tour" }),
    );
    await user.selectOptions(areaSelect(), "leaf-mel");

    const listCategory = screen.getByRole("combobox", {
      name: "Filter by category",
    });
    const listArea = screen.getByRole("combobox", { name: "Filter by area" });
    await user.selectOptions(listArea, "Parking");
    await user.selectOptions(listCategory, "Property");
    expect(listArea).toHaveValue("");
    expect(
      within(listArea).queryByRole("option", { name: "Parking" }),
    ).not.toBeInTheDocument();
    expect(
      within(listArea).getByRole("option", { name: "Gardens" }),
    ).toBeVisible();
    expect(screen.queryByText("Tour staffing")).not.toBeInTheDocument();
    expect(screen.getByText("Property staffing")).toBeVisible();
    expect(areaSelect()).toHaveValue("leaf-mel");
    await user.click(screen.getByRole("button", { name: "Clear All" }));
    expect(screen.getByText("Tour staffing")).toBeVisible();
    expect(screen.getByText("Property staffing")).toBeVisible();
  });
});

describe("Allocation report filters", () => {
  /** Two categories of one event type, each with a same-named area. */
  function reportCatalogue(): SevaAreaNode[] {
    const kitchen = (category: string) =>
      areaNode({
        id: `kitchen-${category}`,
        name: "Kitchen",
        depth: 1,
        parent_id: category,
        children: ["Prep", "Wash"].map((name) =>
          areaNode({
            id: `${name.toLowerCase()}-${category}`,
            name: `${name} (${category})`,
            depth: 2,
            parent_id: `kitchen-${category}`,
          }),
        ),
      });
    return [
      areaNode({ id: "langar", name: "Langar", children: [kitchen("langar")] }),
      areaNode({
        id: "canteen",
        name: "Canteen",
        children: [
          kitchen("canteen"),
          areaNode({
            id: "tea",
            name: "Tea",
            depth: 1,
            parent_id: "canteen",
          }),
        ],
      }),
      // Another event type's category must never be offered.
      areaNode({ id: "other", name: "Satsang Hall", event_type_id: "et-ss" }),
    ];
  }
  const eventFilter = () => screen.getByRole("combobox", { name: "Event" });
  const optionsOf = (select: HTMLSelectElement) =>
    Array.from(select.options).map((o) => o.text);
  const lastFilters = () =>
    report.mock.lastCall?.[0] as Record<string, string | null>;

  beforeEach(() => {
    useSevaAreaFullTree.mockImplementation(
      (_eventType?: string, centreId?: string | null) => ({
        data: centreId ? reportCatalogue() : [],
      }),
    );
  });

  it("enables each filter only after its parent and offers only that parent's children", () => {
    render(<AllocationReportPage />);
    fireEvent.click(screen.getByRole("button", { name: "More filters" }));
    expect(categorySelect()).toBeDisabled();
    expect(areaSelect()).toBeDisabled();
    expect(formSelect("Sub-area")).toBeDisabled();
    expect(optionsOf(categorySelect())).toEqual(["Select an event first"]);

    fireEvent.change(eventFilter(), { target: { value: "event-hba" } });
    // The event's own centre, as on demand planning.
    expect(useSevaAreaFullTree).toHaveBeenLastCalledWith(undefined, "hba");
    expect(categorySelect()).toBeEnabled();
    expect(optionsOf(categorySelect())).toEqual([
      "All categories",
      "Langar",
      "Canteen",
    ]);
    expect(areaSelect()).toBeDisabled();

    fireEvent.change(categorySelect(), { target: { value: "canteen" } });
    expect(areaSelect()).toBeEnabled();
    expect(optionsOf(areaSelect())).toEqual(["All areas", "Kitchen", "Tea"]);
    expect(formSelect("Sub-area")).toBeDisabled();

    fireEvent.change(areaSelect(), { target: { value: "kitchen-canteen" } });
    expect(formSelect("Sub-area")).toBeEnabled();
    expect(optionsOf(formSelect("Sub-area"))).toEqual([
      "All sub-areas",
      "Prep (canteen)",
      "Wash (canteen)",
    ]);
    fireEvent.change(formSelect("Sub-area"), {
      target: { value: "wash-canteen" },
    });
    expect(lastFilters()).toMatchObject({
      eventId: "event-hba",
      categoryId: "canteen",
      areaId: "kitchen-canteen",
      subAreaId: "wash-canteen",
    });
  });

  it("clears and disables every child when a parent changes", () => {
    render(<AllocationReportPage />);
    fireEvent.click(screen.getByRole("button", { name: "More filters" }));
    fireEvent.change(eventFilter(), { target: { value: "event-mel" } });
    fireEvent.change(categorySelect(), { target: { value: "langar" } });
    fireEvent.change(areaSelect(), { target: { value: "kitchen-langar" } });
    fireEvent.change(formSelect("Sub-area"), {
      target: { value: "prep-langar" },
    });

    fireEvent.change(categorySelect(), { target: { value: "" } });
    expect(areaSelect()).toBeDisabled();
    expect(formSelect("Sub-area")).toBeDisabled();
    expect(lastFilters()).toMatchObject({
      eventId: "event-mel",
      categoryId: null,
      areaId: null,
      subAreaId: null,
    });

    fireEvent.change(categorySelect(), { target: { value: "langar" } });
    fireEvent.change(eventFilter(), { target: { value: "" } });
    expect(categorySelect()).toBeDisabled();
    expect(categorySelect()).toHaveValue("");
    expect(lastFilters()).toMatchObject({ eventId: null, categoryId: null });
  });
});
