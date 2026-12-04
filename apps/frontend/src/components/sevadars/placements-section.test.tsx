import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  PlacementVisitBadge,
  PlacementsSection,
  PlacementsSummary,
} from "./placements-section";

const useSevadarPlacements = vi.fn();
const useEligiblePlacementCentres = vi.fn();
const createMutate = vi.fn();
const endMutate = vi.fn();
const endMutateAsync = vi.fn();
const exportHandoff = vi.fn();

vi.mock("@/lib/sevadar-placements-api", () => ({
  useSevadarPlacements: (...args: unknown[]) => useSevadarPlacements(...args),
  useEligiblePlacementCentres: (...args: unknown[]) =>
    useEligiblePlacementCentres(...args),
  useCreateSevadarPlacement: () => ({
    mutate: createMutate,
    isPending: false,
  }),
  useEndSevadarPlacement: () => ({
    mutate: endMutate,
    mutateAsync: endMutateAsync,
    isPending: false,
  }),
}));

vi.mock("@/lib/hosted-guests-api", () => ({
  exportPlacementHandoff: (...args: unknown[]) => exportHandoff(...args),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centres: [
      { id: "home", name: "Melbourne" },
      { id: "ops", name: "Sydney" },
    ],
    centre: { id: "home", name: "Melbourne" },
    centreId: "home",
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isNational: true,
    can: (perm: string) => perm === "sevadar.write",
    canInCentre: (perm: string) => perm === "sevadar.write",
  }),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("PlacementsSection", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  beforeEach(() => {
    useEligiblePlacementCentres.mockReturnValue({
      data: [{ id: "ops", name: "Sydney" }],
    });
    useSevadarPlacements.mockReturnValue({
      data: {
        items: [
          {
            id: "p1",
            sevadar_id: "s1",
            centre_id: "ops",
            centre_name: "Sydney",
            status: "ACTIVE",
            valid_from: "2026-08-01T00:00:00Z",
            reason: "tour",
          },
        ],
      },
      isLoading: false,
    });
  });

  it("lists placements and can end an active one", async () => {
    const user = userEvent.setup({ delay: null });
    endMutateAsync.mockResolvedValue(undefined);
    wrap(
      <PlacementsSection
        sevadarId="s1"
        homeCentreId="home"
        homeCentreName="Melbourne"
      />,
    );
    expect(screen.getByText("Home: Melbourne")).toBeTruthy();
    expect(screen.getByText("Sydney")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "End" }));
    await user.click(screen.getByRole("button", { name: "End placement" }));
    expect(endMutateAsync).toHaveBeenCalledWith("p1");
  });

  it("shows placement dates with a written month", () => {
    wrap(
      <PlacementsSection
        sevadarId="s1"
        homeCentreId="home"
        homeCentreName="Melbourne"
      />,
    );
    expect(screen.getByText("01 Aug 2026")).toBeTruthy();
  });

  it("creates a placement for an eligible centre", async () => {
    useSevadarPlacements.mockReturnValue({
      data: { items: [] },
      isLoading: false,
    });
    const user = userEvent.setup({ delay: null });
    wrap(
      <PlacementsSection
        sevadarId="s1"
        homeCentreId="home"
        homeCentreName="Melbourne"
      />,
    );
    await user.click(screen.getByRole("button", { name: "+ Add placement" }));
    await user.selectOptions(screen.getByRole("combobox"), "ops");
    await user.click(screen.getByRole("button", { name: "+ Add" }));
    expect(createMutate).toHaveBeenCalledWith(
      { centre_id: "ops", reason: null },
      expect.any(Object),
    );
  });

  it("shows summary actions and exports handoff", async () => {
    const user = userEvent.setup({ delay: null });
    const onViewAll = vi.fn();
    exportHandoff.mockResolvedValue({ packet: {}, filename: "handoff.json" });
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:handoff");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    wrap(
      <>
        <PlacementsSummary
          sevadarId="s1"
          homeCentreId="home"
          homeCentreName="Melbourne"
          onViewAll={onViewAll}
        />
        <PlacementVisitBadge sevadarId="s1" homeCentreId="home" />
      </>,
    );

    await user.click(screen.getByRole("button", { name: "Add placement" }));
    await user.click(screen.getByRole("button", { name: "Export handoff" }));

    expect(onViewAll).toHaveBeenCalledOnce();
    expect(exportHandoff).toHaveBeenCalledWith("s1", "p1");
  });
});
