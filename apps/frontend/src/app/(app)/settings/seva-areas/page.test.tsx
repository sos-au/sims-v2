import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EventTypeOption, SevaAreaNode } from "@/lib/api-types";
import SevaAreasPage from "./page";
import { groupCategoriesByEventType } from "./sections";

const useSevaAreaAdminTree = vi.fn();
const useEventTypes = vi.fn();
const createMutate = vi.fn();
const updateMutate = vi.fn();
const useCentre = vi.fn();

vi.mock("@/lib/areas-api", () => ({
  useSevaAreaAdminTree: () => useSevaAreaAdminTree(),
  useEventTypes: () => useEventTypes(),
  useCreateSevaArea: () => ({ mutate: createMutate, isPending: false }),
  useUpdateSevaArea: () => ({ mutate: updateMutate, isPending: false }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => useCentre(),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    canInCentre: (perm: string) => perm === "seva_area.manage",
    isLoading: false,
  }),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

function areaNode(
  overrides: Partial<SevaAreaNode> &
    Pick<SevaAreaNode, "id" | "name" | "event_type_id" | "depth">,
): SevaAreaNode {
  return {
    code: overrides.id,
    is_active: true,
    parent_id: null,
    parent_centre_id: "centre-1",
    sort_order: 0,
    children: [],
    ...overrides,
  };
}

const eventTypes: EventTypeOption[] = [
  { id: "et-regs", code: "regular_seva", name: "Regular Seva" },
  { id: "et-mastr", code: "master_tour", name: "Master Tour" },
];

const tree: SevaAreaNode[] = [
  areaNode({
    id: "cat-admin-regs",
    name: "Administration",
    event_type_id: "et-regs",
    depth: 0,
  }),
  areaNode({
    id: "cat-admin-mastr",
    name: "Administration",
    event_type_id: "et-mastr",
    depth: 0,
  }),
  areaNode({
    id: "cat-property",
    name: "Property",
    event_type_id: "et-regs",
    depth: 0,
  }),
];
const childNode = areaNode({
  id: "area-child",
  name: "Child area",
  event_type_id: "et-regs",
  depth: 1,
  parent_id: "cat-parent",
});
const reparentTree: SevaAreaNode[] = [
  areaNode({
    id: "cat-parent",
    name: "Parent area",
    event_type_id: "et-regs",
    depth: 0,
    children: [childNode],
  }),
];
type MutationCallbacks = {
  onSuccess?: () => void;
  onError?: () => void;
};

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <SevaAreasPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useCentre.mockReset();
  useCentre.mockReturnValue({
    centre: {
      id: "centre-1",
      name: "Test Centre",
      hierarchy_role: "PARENT",
      parent_centre_id: null,
    },
    centres: [
      {
        id: "centre-1",
        name: "Test Centre",
        hierarchy_role: "PARENT",
        parent_centre_id: null,
      },
    ],
    centreId: "centre-1",
  });
  useSevaAreaAdminTree.mockReset();
  useSevaAreaAdminTree.mockReturnValue({ data: tree, isLoading: false });
  useEventTypes.mockReset();
  useEventTypes.mockReturnValue({ data: eventTypes });
  createMutate.mockReset();
  updateMutate.mockReset();
});
afterEach(() => {
  cleanup();
});

describe("groupCategoriesByEventType", () => {
  it("groups categories under their event type in catalogue order", () => {
    const sections = groupCategoriesByEventType(tree, eventTypes);
    expect(sections.map((s) => s.label)).toEqual([
      "Regular Seva",
      "Master Tour",
    ]);
    expect(sections[0].categories.map((c) => c.id)).toEqual([
      "cat-admin-regs",
      "cat-property",
    ]);
    expect(sections[1].categories.map((c) => c.id)).toEqual([
      "cat-admin-mastr",
    ]);
  });
});

describe("SevaAreasPage", () => {
  it("has no kicker above the title", () => {
    renderPage();
    const title = screen.getByRole("heading", { level: 1, name: "Seva Areas" });
    expect(title.previousElementSibling).toBeNull();
  });

  it("renders names without internal taxonomy references", () => {
    renderPage();
    expect(screen.queryByText("regular_seva")).not.toBeInTheDocument();
    expect(screen.queryByText("master_tour")).not.toBeInTheDocument();
  });
  it("renders event-type section headings for the admin tree", () => {
    renderPage();
    expect(
      screen.getByRole("heading", { name: "Regular Seva", level: 2 }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Master Tour", level: 2 }),
    ).toBeVisible();
    expect(
      screen
        .getAllByText("Administration")
        .filter((element) => element.tagName === "SPAN"),
    ).toHaveLength(2);
    expect(
      screen
        .getAllByText("Property")
        .filter((element) => element.tagName === "SPAN"),
    ).toHaveLength(1);
  });
  it("explains which parent catalogue a satellite uses", () => {
    const parent = {
      id: "centre-1",
      name: "Melbourne",
      hierarchy_role: "PARENT",
      parent_centre_id: null,
    };
    const satellite = {
      id: "centre-2",
      name: "Launceston Satellite",
      hierarchy_role: "SATELLITE",
      parent_centre_id: "centre-1",
    };
    useCentre.mockReturnValue({
      centre: satellite,
      centres: [parent, satellite],
      centreId: satellite.id,
    });
    renderPage();
    expect(
      screen.getByText(
        "Using Melbourne's catalogue. Categories are managed by the parent centre.",
      ),
    ).toBeVisible();
  });
  it("uses a bottom-aligned responsive creation grid", () => {
    renderPage();
    const form = screen
      .getByRole("button", { name: "Add category" })
      .closest("form");
    expect(form).not.toBeNull();
    expect(form?.querySelector(":scope > .row")).toBeNull();
    expect(form?.querySelectorAll(":scope > .task8-field")).toHaveLength(2);
    expect(form?.style.display).toBe("grid");
    expect(form?.style.alignItems).toBe("end");
    expect(form?.style.gridTemplateColumns).toBe(
      "repeat(auto-fit, minmax(160px, 1fr))",
    );
    expect(screen.getByPlaceholderText("e.g. Langar").style.width).toBe("100%");
    expect(
      screen.getByRole("combobox", { name: "Event type" }).style.width,
    ).toBe("100%");
    expect(
      screen.getByRole("button", { name: "Add category" }).style.justifySelf,
    ).toBe("start");
    expect(screen.getByPlaceholderText("e.g. Langar").style.height).toBe(
      "38px",
    );
    expect(
      screen.getByRole("combobox", { name: "Event type" }).style.height,
    ).toBe("38px");
    expect(
      screen.getByRole("button", { name: "Add category" }).style.height,
    ).toBe("38px");
  });

  it("clears the create error after a successful retry", async () => {
    createMutate
      .mockImplementationOnce((_body: unknown, callbacks: MutationCallbacks) =>
        callbacks.onError?.(),
      )
      .mockImplementationOnce((_body: unknown, callbacks: MutationCallbacks) =>
        callbacks.onSuccess?.(),
      );
    const user = userEvent.setup({ delay: null });
    renderPage();
    await user.type(screen.getByPlaceholderText("e.g. Langar"), "New area");
    await user.selectOptions(screen.getByLabelText("Event type"), "et-regs");
    await user.click(screen.getByRole("button", { name: "Add category" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not add category",
    );
    await user.click(screen.getByRole("button", { name: "Add category" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("clears a reparent error after a successful retry", async () => {
    useSevaAreaAdminTree.mockReturnValue({
      data: reparentTree,
      isLoading: false,
    });
    updateMutate
      .mockImplementationOnce((_body: unknown, callbacks: MutationCallbacks) =>
        callbacks.onError?.(),
      )
      .mockImplementationOnce((_body: unknown, callbacks: MutationCallbacks) =>
        callbacks.onSuccess?.(),
      );
    const user = userEvent.setup({ delay: null });
    renderPage();
    await user.click(screen.getByRole("button", { name: "Expand" }));
    const parentSelect = screen.getByRole("combobox", {
      name: "Parent for Child area",
    });
    await user.selectOptions(parentSelect, "cat-parent");
    expect(screen.getByRole("alert")).toHaveTextContent("Could not move area");
    await user.selectOptions(parentSelect, "cat-parent");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
