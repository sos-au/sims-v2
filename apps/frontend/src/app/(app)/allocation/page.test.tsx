import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SevaAreaNode } from "@/lib/api-types";
import AllocationDemandPage from "./page";

const useSevaAreaFullTree = vi.fn();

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
  useCurrentUser: () => ({ can: () => true, isLoading: false }),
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
  useSevaDemandList: () => ({ data: [], isLoading: false, isError: false }),
  useCreateSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useSoftDeleteSevaDemand: () => ({ mutate: vi.fn(), isPending: false }),
  useAllocationReport: () => ({ data: { rows: [] } }),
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
