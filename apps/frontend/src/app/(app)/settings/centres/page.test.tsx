import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Centre } from "@/lib/api-types";
import CentresPage from "./page";

const useCentre = vi.fn();
const useCurrentUser = vi.fn();
const createMutateAsync = vi.fn();
const updateMutateAsync = vi.fn();
const deactivateMutateAsync = vi.fn();

vi.mock("@/components/centre-context", () => ({
  useCentre: () => useCentre(),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => useCurrentUser(),
}));
vi.mock("@/lib/centres-api", () => ({
  useCreateCentre: () => ({ mutateAsync: createMutateAsync, isPending: false }),
  useUpdateCentre: () => ({ mutateAsync: updateMutateAsync, isPending: false }),
  useDeactivateCentre: () => ({
    mutateAsync: deactivateMutateAsync,
    isPending: false,
  }),
}));
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

function centre(
  overrides: Partial<Centre> & Pick<Centre, "id" | "name" | "code">,
): Centre {
  return {
    classification: "SATSANG",
    hierarchy_role: "PARENT",
    parent_centre_id: null,
    is_active: true,
    notes: null,
    postcode: null,
    state: null,
    street_address: null,
    suburb: null,
    timezone: "Australia/Melbourne",
    topology_version: 1,
    ...overrides,
  };
}

const melbourne = centre({ id: "centre-mel", name: "Melbourne", code: "MEL" });
const sydney = centre({ id: "centre-syd", name: "Sydney", code: "SYD" });
const launceston = centre({
  id: "centre-laun",
  name: "Launceston Satellite",
  code: "LAU",
  hierarchy_role: "SATELLITE",
  parent_centre_id: melbourne.id,
});

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <CentresPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useCentre.mockReset();
  useCentre.mockReturnValue({
    centre: melbourne,
    centres: [melbourne, sydney, launceston],
    centreId: melbourne.id,
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  });
  useCurrentUser.mockReset();
  useCurrentUser.mockReturnValue({
    can: () => true,
    isLoading: false,
    canInCentre: () => true,
  });
  createMutateAsync.mockReset().mockResolvedValue(melbourne);
  updateMutateAsync.mockReset().mockResolvedValue(launceston);
  deactivateMutateAsync.mockReset().mockResolvedValue(launceston);
});

afterEach(() => {
  cleanup();
});

describe("CentresPage", () => {
  it("has no kicker above the title", () => {
    renderPage();
    const title = screen.getByRole("heading", { level: 1, name: "Centres" });
    expect(title.previousElementSibling).toBeNull();
  });

  it("shows centre hierarchy and catalogue ownership", () => {
    renderPage();

    expect(
      screen.getByRole("heading", { name: "Centres", level: 1 }),
    ).toBeVisible();
    expect(screen.getAllByText("Parent catalogue: Melbourne")).toHaveLength(2);
    expect(screen.getByText("Satellite")).toBeVisible();
    expect(screen.getByText("Launceston Satellite")).toBeVisible();
  });

  it("reports centre load failures with a retry action", async () => {
    const user = userEvent.setup({ delay: null });
    const refetch = vi.fn().mockResolvedValue({});
    useCentre.mockReturnValue({
      centres: [],
      isLoading: false,
      isError: true,
      refetch,
    });

    renderPage();

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not load centres. Try again.",
    );
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("shows write actions only for centres in the user's write scope", () => {
    useCurrentUser.mockReturnValue({
      can: () => true,
      canInCentre: (_permission: string, centreId: string | null) =>
        centreId === melbourne.id,
      isLoading: false,
    });
    renderPage();

    expect(
      screen.getByRole("button", { name: "Edit Melbourne" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Edit Launceston Satellite" }),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText("Read only")).toHaveLength(2);
  });

  it("saves a satellite parent change through the centre API", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();

    await user.click(
      screen.getByRole("button", { name: "Edit Launceston Satellite" }),
    );
    expect(screen.queryByLabelText("Centre code")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Parent centre"), sydney.id);
    await user.click(screen.getByRole("button", { name: "Save centre" }));

    expect(updateMutateAsync).toHaveBeenCalledWith({
      centreId: launceston.id,
      body: expect.objectContaining({
        hierarchy_role: "SATELLITE",
        parent_centre_id: sydney.id,
      }),
    });
    expect(updateMutateAsync.mock.calls[0][0].body).not.toHaveProperty("code");
    expect(updateMutateAsync.mock.calls[0][0].body).not.toHaveProperty(
      "timezone",
    );
  });

  it("renders API validation errors without throwing", async () => {
    createMutateAsync.mockRejectedValueOnce({
      response: {
        data: { detail: [{ msg: "Centre name is already in use" }] },
      },
    });
    const user = userEvent.setup({ delay: null });
    renderPage();

    await user.type(screen.getByLabelText("Centre name"), "Brisbane");
    await user.selectOptions(
      screen.getByLabelText("Catalogue source"),
      sydney.id,
    );
    await user.click(screen.getByRole("button", { name: "Create centre" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Centre name is already in use",
    );
  });
  it("requires a catalogue source when creating a new parent", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();

    await user.click(screen.getByRole("button", { name: "Add centre" }));
    await user.type(screen.getByLabelText("Centre name"), "Brisbane");
    await user.selectOptions(
      screen.getByLabelText("Catalogue source"),
      sydney.id,
    );
    await user.selectOptions(
      screen.getByLabelText("State or territory"),
      "QLD",
    );
    await user.click(screen.getByRole("button", { name: "Create centre" }));

    expect(createMutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Brisbane",
        classification: "SATSANG",
        hierarchy_role: "PARENT",
        parent_centre_id: null,
        state: "QLD",
        catalogue_source_centre_id: sydney.id,
      }),
    );
  });
});
