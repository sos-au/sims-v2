import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EventRead, SevaAreaNode, SevaRecord } from "@/lib/api-types";
import { initialSelection, SevaDialog } from "./seva-dialog";

const useSevaAreaFullTree = vi.fn();
const useEvents = vi.fn();
const createMutate = vi.fn();

vi.mock("@/lib/areas-api", () => ({
  useSevaAreaFullTree: (...args: unknown[]) => useSevaAreaFullTree(...args),
}));

vi.mock("@/lib/events-api", () => ({
  useEvents: (...args: unknown[]) => useEvents(...args),
}));

vi.mock("@/lib/seva-api", () => ({
  useCreateSeva: () => ({ mutate: createMutate, isPending: false }),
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
    parent_centre_id: "centre-1",
    sort_order: 0,
    children: [],
    ...overrides,
  };
}

const tree: SevaAreaNode[] = [
  areaNode({
    id: "cat-1",
    name: "Administration",
    depth: 0,
    event_type_id: "et-1",
    children: [
      areaNode({
        id: "area-1",
        name: "Kitchen",
        depth: 1,
        event_type_id: "et-1",
        parent_id: "cat-1",
        children: [
          areaNode({
            id: "leaf-1",
            name: "Kitchen",
            depth: 2,
            event_type_id: "et-1",
            parent_id: "area-1",
          }),
        ],
      }),
    ],
  }),
  areaNode({
    id: "cat-2",
    name: "Administration",
    depth: 0,
    event_type_id: "et-2",
    children: [
      areaNode({
        id: "area-2",
        name: "Office",
        depth: 1,
        event_type_id: "et-2",
        parent_id: "cat-2",
        children: [
          areaNode({
            id: "leaf-2",
            name: "Office",
            depth: 2,
            event_type_id: "et-2",
            parent_id: "area-2",
          }),
        ],
      }),
    ],
  }),
];

const events: EventRead[] = [
  {
    id: "event-1",
    centre_id: "centre-1",
    event_type_id: "et-1",
    name: "Weekly satsang",
    is_active: true,
  } as EventRead,
  {
    id: "event-2",
    centre_id: "centre-1",
    event_type_id: "et-2",
    name: "Master Tour Melbourne",
    is_active: true,
  } as EventRead,
];

const seva: SevaRecord = {
  id: "seva-1",
  seva_area_id: "leaf-1",
  category: "Administration",
  area: "Kitchen",
  sub_area: "Kitchen",
  role: "SEVADAR",
  status: "ACTIVE",
  start_date: "2026-01-01",
  end_date: null,
  event_id: "event-1",
  event_name: "Weekly satsang",
  comments: "Existing note",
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
        {...props}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useSevaAreaFullTree.mockReset();
  useSevaAreaFullTree.mockReturnValue({ data: tree });
  useEvents.mockReset();
  useEvents.mockReturnValue({ data: events });
  createMutate.mockReset();
});

afterEach(() => {
  cleanup();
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
      comments: "Existing note",
    });
  });

  it("resolves a depth-1 area leaf", () => {
    const depth1Tree: SevaAreaNode[] = [
      areaNode({
        id: "cat-d1",
        name: "Property",
        depth: 0,
        children: [
          areaNode({
            id: "area-leaf",
            name: "Pool",
            depth: 1,
            parent_id: "cat-d1",
          }),
        ],
      }),
    ];
    const depth1Seva = { ...seva, seva_area_id: "area-leaf", sub_area: null };
    expect(
      initialSelection(depth1Seva, depth1Tree, "2026-08-10"),
    ).toMatchObject({
      categoryId: "cat-d1",
      areaId: "area-leaf",
      leafId: "area-leaf",
    });
  });
});

describe("SevaDialog add mode — explicit Event", () => {
  it("requires an Event before offering taxonomy for that event type", async () => {
    const user = userEvent.setup({ delay: null });
    renderDialog();

    expect(screen.getByRole("heading", { name: "Add seva" })).toBeVisible();
    expect(
      screen.getByText(
        "Select an event, then assign a seva area for that event type",
      ),
    ).toBeVisible();

    const selects = screen.getAllByRole("combobox");
    const eventSelect = selects[0];
    const categorySelect = selects[1];
    expect(eventSelect).toBeEnabled();
    expect(categorySelect).toBeDisabled();

    await user.selectOptions(eventSelect, "event-1");
    expect(categorySelect).toBeEnabled();

    // Same category name under et-2 must not appear once Event et-1 is chosen.
    const categoryOptions = Array.from(
      categorySelect.querySelectorAll("option"),
    ).map((o) => o.value);
    expect(categoryOptions).toContain("cat-1");
    expect(categoryOptions).not.toContain("cat-2");
  });

  it("posts the selected event_id with the leaf on save", async () => {
    const user = userEvent.setup({ delay: null });
    renderDialog();

    const selects = screen.getAllByRole("combobox");
    await user.selectOptions(selects[0], "event-1");
    await user.selectOptions(selects[1], "cat-1");
    await user.selectOptions(selects[2], "area-1");
    await user.selectOptions(selects[3], "leaf-1");
    const comments = screen.getByLabelText("Comments");
    await user.type(comments, "  Note from desk  ");
    expect(comments).toHaveValue("  Note from desk  ");
    await user.click(screen.getByRole("button", { name: "Add seva" }));

    expect(createMutate).toHaveBeenCalledOnce();
    expect(createMutate.mock.calls[0][0]).toMatchObject({
      event_id: "event-1",
      seva_area_id: "leaf-1",
      role: "SEVADAR",
      comments: "Note from desk",
    });
  });
});

describe("SevaDialog edit mode", () => {
  it("shows the existing event and filters taxonomy by its type", () => {
    renderDialog({ seva });
    expect(screen.getByRole("heading", { name: "Edit seva" })).toBeVisible();
    expect(
      screen.getByText("Weekly satsang", { selector: "div" }),
    ).toBeVisible();

    const selects = screen.getAllByRole("combobox");
    // Event is display-only in edit; first combobox is Category.
    expect(selects[0]).toHaveValue("cat-1");
    expect(selects[1]).toHaveValue("area-1");
    expect(selects[2]).toHaveValue("leaf-1");
    expect(screen.getByLabelText("Comments")).toHaveValue("Existing note");

    const categoryOptions = Array.from(
      selects[0].querySelectorAll("option"),
    ).map((o) => o.value);
    expect(categoryOptions).toContain("cat-1");
    expect(categoryOptions).not.toContain("cat-2");
  });

  it("renders the edit form even when the area tree is still empty", () => {
    useSevaAreaFullTree.mockReturnValue({ data: [] });
    renderDialog({ seva });
    expect(screen.getByRole("heading", { name: "Edit seva" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeVisible();
  });
});

describe("assignment roles", () => {
  it("offers only the approved assignment roles", () => {
    renderDialog();
    const roleSelect = screen.getAllByRole("combobox")[4];
    expect(
      Array.from(roleSelect.querySelectorAll("option")).map((o) => o.value),
    ).toEqual([
      "SEVADAR",
      "HEAD_SEVADAR",
      "SECOND_INCHARGE",
      "RELIEF_SEVADAR",
      "ASSISTANT_SECRETARY",
      "TREASURER",
      "CONVENOR",
      "SECRETARY",
      "NATIONAL_TREASURER",
      "CHAIRMAN",
      "REPRESENTATIVE",
      "THIRD_INCHARGE",
      "SECONDARY",
      "SECONDARY_BEFORE",
      "SECONDARY_AFTER",
    ]);
  });
});

describe("Seva dialog Master Tour category", () => {
  const masterTourTree: SevaAreaNode[] = [
    areaNode({
      id: "cat-mt",
      name: "Master Tour",
      depth: 0,
      event_type_id: "et-2",
      children: [
        areaNode({
          id: "area-mt",
          name: "Langar",
          depth: 1,
          event_type_id: "et-2",
          parent_id: "cat-mt",
        }),
      ],
    }),
    areaNode({
      id: "cat-admin",
      name: "Administration",
      depth: 0,
      event_type_id: "et-2",
      children: [
        areaNode({
          id: "area-reg",
          name: "Attendance Register",
          depth: 1,
          event_type_id: "et-2",
          parent_id: "cat-admin",
        }),
      ],
    }),
  ];

  const categoryNames = () =>
    Array.from(
      (
        screen
          .getByText("Category")
          .closest("label")!
          .querySelector("select") as HTMLSelectElement
      ).options,
    ).map((o) => o.text);

  it("offers the Master Tour category for a Master Tour event", async () => {
    const user = userEvent.setup({ delay: null });
    useSevaAreaFullTree.mockReturnValue({ data: masterTourTree });
    renderDialog();

    await user.selectOptions(
      screen.getByText("Event").closest("label")!.querySelector("select")!,
      "event-2",
    );

    expect(categoryNames()).toContain("Master Tour");
  });

  it("still withholds the Attendance Register area", async () => {
    const user = userEvent.setup({ delay: null });
    useSevaAreaFullTree.mockReturnValue({ data: masterTourTree });
    renderDialog();

    await user.selectOptions(
      screen.getByText("Event").closest("label")!.querySelector("select")!,
      "event-2",
    );
    await user.selectOptions(
      screen.getByText("Category").closest("label")!.querySelector("select")!,
      "cat-admin",
    );

    const areaSelect = screen
      .getByText("Area")
      .closest("label")!
      .querySelector("select") as HTMLSelectElement;
    expect(Array.from(areaSelect.options).map((o) => o.text)).not.toContain(
      "Attendance Register",
    );
  });
});
