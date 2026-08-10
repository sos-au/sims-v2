import * as React from "react";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SevaAreaNode, SevaRecord } from "@/lib/api-types";
import { initialSelection, SevaDialog } from "./seva-dialog";

const useSevaAreaFullTree = vi.fn();

vi.mock("@/lib/areas-api", () => ({
  useSevaAreaFullTree: (...args: unknown[]) => useSevaAreaFullTree(...args),
}));

vi.mock("@/lib/seva-api", () => ({
  useCreateSeva: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSeva: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: {
      id: "centre-1",
      name: "Melbourne",
      timezone: "Australia/Melbourne",
    },
    centreId: "centre-1",
  }),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

function areaNode(
  overrides: Partial<SevaAreaNode> & Pick<SevaAreaNode, "id" | "name">,
): SevaAreaNode {
  return {
    code: overrides.id,
    depth: 0,
    event_type_id: "et-1",
    is_active: true,
    parent_id: null,
    children: [],
    ...overrides,
  };
}

const tree: SevaAreaNode[] = [
  areaNode({
    id: "cat-1",
    name: "Community Seva",
    depth: 0,
    children: [
      areaNode({
        id: "area-1",
        name: "Kitchen",
        depth: 1,
        parent_id: "cat-1",
        children: [
          areaNode({
            id: "leaf-1",
            name: "Kitchen",
            depth: 2,
            parent_id: "area-1",
          }),
        ],
      }),
    ],
  }),
];

const seva: SevaRecord = {
  id: "seva-1",
  seva_area_id: "leaf-1",
  category: "Community Seva",
  area: "Kitchen",
  sub_area: "Kitchen",
  role: "SEVADAR",
  status: "ACTIVE",
  start_date: "2026-01-01",
  end_date: null,
  event_id: "event-1",
  event_name: "Weekly satsang",
};

function renderDialog(
  props: Partial<React.ComponentProps<typeof SevaDialog>> = {},
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <SevaDialog
        open
        onOpenChange={vi.fn()}
        sevadarId="sevadar-1"
        seva={seva}
        {...props}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useSevaAreaFullTree.mockReset();
  useSevaAreaFullTree.mockReturnValue({ data: tree });
});

describe("initialSelection", () => {
  it("resolves category and area for a depth-2 leaf", () => {
    expect(initialSelection(seva, tree, "2026-08-10")).toMatchObject({
      categoryId: "cat-1",
      areaId: "area-1",
      leafId: "leaf-1",
      role: "SEVADAR",
      statusVal: "ACTIVE",
      startDate: "2026-01-01",
    });
  });

  it("resolves a depth-1 area leaf", () => {
    const depth1Tree: SevaAreaNode[] = [
      areaNode({
        id: "cat-2",
        name: "Property",
        depth: 0,
        children: [
          areaNode({
            id: "area-leaf",
            name: "Pool",
            depth: 1,
            parent_id: "cat-2",
          }),
        ],
      }),
    ];
    const depth1Seva = { ...seva, seva_area_id: "area-leaf", sub_area: null };
    expect(
      initialSelection(depth1Seva, depth1Tree, "2026-08-10"),
    ).toMatchObject({
      categoryId: "cat-2",
      areaId: "area-leaf",
      leafId: "area-leaf",
    });
  });
});

describe("SevaDialog edit mode", () => {
  it("loads the unfiltered seva-area tree (no REGS event_type)", () => {
    renderDialog();
    expect(useSevaAreaFullTree).toHaveBeenCalledWith();
    expect(useSevaAreaFullTree.mock.calls[0]).toEqual([]);
  });

  it("renders the edit form even when the area tree is still empty", () => {
    useSevaAreaFullTree.mockReturnValue({ data: [] });
    renderDialog();
    expect(screen.getByRole("heading", { name: "Edit seva" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeVisible();
  });

  it("pre-fills the area picker from the existing seva leaf", () => {
    renderDialog();
    expect(screen.getByRole("heading", { name: "Edit seva" })).toBeVisible();
    const selects = screen.getAllByRole("combobox");
    // Category, Area, Sub-area, Role, Status
    expect(selects[0]).toHaveValue("cat-1");
    expect(selects[1]).toHaveValue("area-1");
    expect(selects[2]).toHaveValue("leaf-1");
  });
});
