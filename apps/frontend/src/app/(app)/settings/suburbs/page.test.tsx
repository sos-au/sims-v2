import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SuburbsSettingsPage from "./page";

const useManagedSuburbs = vi.fn();
const createMutate = vi.fn();
const updateMutate = vi.fn();
const deleteMutate = vi.fn();
const useCurrentUser = vi.fn();

vi.mock("@/lib/suburbs-api", () => ({
  useManagedSuburbs: () => useManagedSuburbs(),
  useCreateSuburb: () => ({ mutate: createMutate, isPending: false }),
  useUpdateSuburb: () => ({ mutate: updateMutate, isPending: false }),
  useDeleteSuburb: () => ({ mutate: deleteMutate, isPending: false }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => useCurrentUser(),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const suburbs = [
  { id: "sub-1", name: "Carlton", postcode: "3053", state: "VIC" },
  { id: "sub-2", name: "Richmond", postcode: "3121", state: "VIC" },
];

beforeEach(() => {
  useManagedSuburbs.mockReset().mockReturnValue({
    data: suburbs,
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  });
  createMutate.mockReset();
  updateMutate.mockReset();
  deleteMutate.mockReset();
  useCurrentUser
    .mockReset()
    .mockReturnValue({ can: () => true, isLoading: false });
});

afterEach(() => cleanup());

describe("SuburbsSettingsPage", () => {
  it("has no kicker above the title", () => {
    render(<SuburbsSettingsPage />);
    const title = screen.getByRole("heading", { level: 1, name: "Suburbs" });
    expect(title.previousElementSibling).toBeNull();
  });

  it("renders the canonical catalogue and creates a state-scoped suburb", async () => {
    const user = userEvent.setup({ delay: null });
    render(<SuburbsSettingsPage />);

    expect(
      screen.getByRole("heading", { name: "Suburbs", level: 1 }),
    ).toBeVisible();
    expect(screen.getByText("Carlton")).toBeVisible();
    await user.type(screen.getByLabelText("Suburb name"), "Footscray");
    await user.selectOptions(
      screen.getByLabelText("State or territory"),
      "VIC",
    );
    await user.type(screen.getByLabelText("Postcode"), "3011");
    await user.click(screen.getByRole("button", { name: "Add suburb" }));

    expect(createMutate).toHaveBeenCalledWith(
      { name: "Footscray", state: "VIC", postcode: "3011" },
      expect.any(Object),
    );
  });

  it("updates and confirms removal without using a modal", async () => {
    const user = userEvent.setup({ delay: null });
    updateMutate.mockImplementation(
      (_body: unknown, options: { onSuccess?: () => void }) => {
        options.onSuccess?.();
      },
    );
    render(<SuburbsSettingsPage />);

    await user.click(screen.getAllByRole("button", { name: "Edit" })[0]);
    await user.clear(
      screen.getByRole("textbox", { name: "Edit Carlton name" }),
    );
    await user.type(
      screen.getByRole("textbox", { name: "Edit Carlton name" }),
      "Carlton North",
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(updateMutate).toHaveBeenCalledWith(
      { name: "Carlton North", postcode: "3053" },
      expect.any(Object),
    );

    await user.click(screen.getAllByRole("button", { name: "Remove" })[0]);
    expect(
      screen.getByRole("button", { name: "Confirm remove" }),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Confirm remove" }));
    expect(deleteMutate).toHaveBeenCalledWith("sub-1", expect.any(Object));
  });

  it("does not expose catalogue controls without suburb.manage", () => {
    useCurrentUser.mockReturnValue({ can: () => false, isLoading: false });
    render(<SuburbsSettingsPage />);

    expect(
      screen.getByRole("heading", { name: "Not authorized", level: 1 }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Add suburb" }),
    ).not.toBeInTheDocument();
  });
});
