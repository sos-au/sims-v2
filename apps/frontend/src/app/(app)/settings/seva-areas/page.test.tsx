import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EventTypeOption, SevaAreaNode } from "@/lib/api-types";
import SevaAreasPage, { groupCategoriesByEventType } from "./page";

const useSevaAreaAdminTree = vi.fn();
const useEventTypes = vi.fn();
const createMutate = vi.fn();
const updateMutate = vi.fn();

vi.mock("@/lib/areas-api", () => ({
  useSevaAreaAdminTree: () => useSevaAreaAdminTree(),
  useEventTypes: () => useEventTypes(),
  useCreateSevaArea: () => ({ mutate: createMutate, isPending: false }),
  useUpdateSevaArea: () => ({ mutate: updateMutate, isPending: false }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centre: { name: "Test Centre" }, centreId: "centre-1" }),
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
  { id: "et-regs", code: "LEGACY-REGS", name: "Regular Seva" },
  { id: "et-mastr", code: "LEGACY-MASTR", name: "Master Tour" },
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
  it("renders event-type section headings for the admin tree", () => {
    renderPage();
    expect(
      screen.getByRole("heading", { name: "Regular Seva", level: 2 }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Master Tour", level: 2 }),
    ).toBeVisible();
    expect(screen.getAllByText("Administration")).toHaveLength(2);
    expect(screen.getByText("Property")).toBeVisible();
  });
  it("clears the create error after a successful retry", async () => {
    createMutate
      .mockImplementationOnce((_body: unknown, callbacks: MutationCallbacks) =>
        callbacks.onError?.(),
      )
      .mockImplementationOnce((_body: unknown, callbacks: MutationCallbacks) =>
        callbacks.onSuccess?.(),
      );
    const user = userEvent.setup();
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
    const user = userEvent.setup();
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
