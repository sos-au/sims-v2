import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import EditSangatPage from "./page";

const { updateMutate, useSangat } = vi.hoisted(() => ({
  updateMutate: vi.fn(),
  useSangat: vi.fn(),
}));
const baseSangat = {
  id: "sangat-1",
  first_name: "Aditi",
  last_name: "Shah",
  middle_name: null,
  title: null,
  gender: "F",
  mobile: "+61491570001",
  alt_phone: null,
  status: "ACTIVE",
  contact_preference: "UNSPECIFIED",
  comments: null,
  on_waitlist: false,
  sevadar: {
    id: "sevadar-1",
    status: "Active",
    has_active_seva: true,
  },
  household: [],
  family_id: null,
  family_label: null,
  suburb: "Glenroy",
  photo_url: null,
};

vi.mock("next/navigation", () => ({
  useParams: () => ({ sangatId: "sangat-1" }),
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "centre-1", state: "VIC" },
    centreId: "centre-1",
  }),
}));

vi.mock("@/lib/sangat-api", () => ({
  useSangat,
  useUpdateSangat: () => ({ mutate: updateMutate }),
  useFamilies: () => ({ data: [] }),
  useAssignFamily: () => ({ mutate: vi.fn(), isPending: false }),
  useUploadFamilyPhoneTree: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteFamilyPhoneTree: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/components/suburb-input", () => ({
  SuburbInput: (props: { placeholder?: string }) => (
    <input placeholder={props.placeholder} />
  ),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

beforeEach(() => {
  useSangat.mockReturnValue({ isLoading: false, data: baseSangat });
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("Sangat edit form", () => {
  it("submits current member details from the edit form", () => {
    updateMutate.mockImplementation(
      (_form: unknown, options: { onSuccess: () => void }) =>
        options.onSuccess(),
    );
    render(<EditSangatPage />);

    expect(screen.queryByText("Profile photo")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /change photo/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Email")).not.toBeInTheDocument();
    expect(screen.queryByText("Year of birth")).not.toBeInTheDocument();
    expect(screen.queryByText("Current occupation")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({ first_name: "Aditi", last_name: "Shah" }),
      expect.objectContaining({
        onSuccess: expect.any(Function),
        onError: expect.any(Function),
      }),
    );
  });

  it("requires Pipeline fields when waitlist is selected", () => {
    updateMutate.mockImplementation(
      (_form: unknown, options: { onSuccess: () => void }) =>
        options.onSuccess(),
    );
    render(<EditSangatPage />);

    fireEvent.click(screen.getByRole("checkbox", { name: /on the seva waitlist/i }));
    expect(screen.getByText("Pipeline details")).toBeInTheDocument();
    fireEvent.change(
      screen.getByText("Email").closest("label")!.querySelector("input")!,
      { target: { value: "aditi@example.com" } },
    );
    fireEvent.change(
      screen.getByText("Birth year").closest("label")!.querySelector("input")!,
      { target: { value: "1990" } },
    );
    fireEvent.change(
      screen
        .getByText("Current occupation")
        .closest("label")!
        .querySelector("input")!,
      { target: { value: "Engineer" } },
    );
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        waitlist: {
          on_waitlist: true,
          email: "aditi@example.com",
          birth_year: 1990,
          current_occupation: "Engineer",
        },
      }),
      expect.any(Object),
    );
  });
  it("allows Active-Seva people to activate the waitlist without Pipeline fields", () => {
    updateMutate.mockImplementation(
      (_form: unknown, options: { onSuccess: () => void }) =>
        options.onSuccess(),
    );
    render(<EditSangatPage />);
    fireEvent.click(screen.getByRole("checkbox", { name: /on the seva waitlist/i }));
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));
    expect(updateMutate).toHaveBeenCalled();
  });

  it("preserves existing Pipeline fields for unrelated Sangat edits", () => {
    useSangat.mockReturnValue({
      isLoading: false,
      data: {
        ...baseSangat,
        on_waitlist: true,
        sevadar: {
          id: "sevadar-1",
          status: "Pipeline",
          birth_year: 1985,
          current_occupation: "Existing occupation",
          email: "existing@example.com",
          has_active_seva: false,
        },
      },
    });
    updateMutate.mockImplementation(
      (_form: unknown, options: { onSuccess: () => void }) =>
        options.onSuccess(),
    );
    render(<EditSangatPage />);

    fireEvent.change(screen.getByDisplayValue("Aditi"), {
      target: { value: "Aditi updated" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        first_name: "Aditi updated",
        waitlist: {
          on_waitlist: true,
          email: "existing@example.com",
          birth_year: 1985,
          current_occupation: "Existing occupation",
        },
      }),
      expect.any(Object),
    );
  });
});
