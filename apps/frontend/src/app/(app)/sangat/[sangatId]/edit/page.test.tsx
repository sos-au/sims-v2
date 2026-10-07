import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import EditSangatPage from "./page";

const { updateMutate, assignMutate, useSangat } = vi.hoisted(() => ({
  updateMutate: vi.fn(),
  assignMutate: vi.fn(),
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

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "centre-1", state: "VIC" },
    centreId: "centre-1",
    centres: [
      { id: "centre-1", name: "Melbourne", state: "VIC" },
      { id: "centre-2", name: "Sydney", state: "NSW" },
    ],
  }),
}));

vi.mock("@/lib/sangat-api", () => ({
  useSangat,
  useUpdateSangat: () => ({
    mutate: updateMutate,
    mutateAsync: updateMutate,
    isPending: false,
  }),
  useFamilies: () => ({
    data: [
      {
        id: "family-2",
        centre_id: "centre-1",
        suburb: "Craigieburn",
        sangat_count: 2,
        sevadar_count: 0,
        human_ref: "FAM-HBA-000002",
        sangats: [
          {
            id: "s-2",
            first_name: "Ravi",
            last_name: "Patel",
            is_sevadar: false,
          },
        ],
      },
    ],
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
  }),
  useAssignFamily: () => ({
    mutate: assignMutate,
    mutateAsync: assignMutate,
    isPending: false,
  }),
  useUploadFamilyPhoneTree: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteFamilyPhoneTree: () => ({ mutate: vi.fn(), isPending: false }),
  SANGAT_STATUS_OPTIONS: [
    { value: "ACTIVE", label: "Active" },
    { value: "INACTIVE", label: "Inactive" },
    { value: "LEFT_COUNTRY", label: "Left country" },
    { value: "OPTOUT", label: "Opted out" },
    { value: "MOVED_INTERSTATE", label: "Moved interstate" },
    { value: "UNREACHABLE_BY_PHONE", label: "Unreachable by phone" },
  ],
}));

vi.mock("@/components/suburb-input", () => ({
  SuburbInput: (props: {
    placeholder?: string;
    value?: string;
    onChange?: (value: string) => void;
  }) => (
    <input
      placeholder={props.placeholder}
      value={props.value ?? ""}
      onChange={(e) => props.onChange?.(e.target.value)}
    />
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
  vi.clearAllMocks();
});

describe("Sangat edit form", () => {
  it("submits current member details from the edit form", async () => {
    updateMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    expect(screen.queryByText("Profile photo")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /change photo/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Email")).not.toBeInTheDocument();
    expect(screen.queryByText("Year of birth")).not.toBeInTheDocument();
    expect(screen.queryByText("Current occupation")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenCalledWith(
        expect.objectContaining({ first_name: "Aditi", last_name: "Shah" }),
      );
    });
    expect(assignMutate).not.toHaveBeenCalled();
  });

  it("does not assign family until save changes", async () => {
    const user = userEvent.setup();
    updateMutate.mockResolvedValue({});
    assignMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    await user.click(
      screen.getByRole("combobox", { name: "Find existing family" }),
    );
    fireEvent.mouseDown(
      screen.getByText(
        /Ravi Patel · Craigieburn · 2 member\(s\) · FAM-HBA-000002/,
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: /^Assign$/ }));

    expect(assignMutate).not.toHaveBeenCalled();
    expect(screen.getByText(/Pending family:/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenCalled();
      expect(assignMutate).toHaveBeenCalledWith({
        family_id: "family-2",
      });
    });
  });

  it("submits household suburb updates with the edit form", async () => {
    updateMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    fireEvent.change(screen.getByPlaceholderText("Household suburb"), {
      target: { value: "Reservoir" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenCalledWith(
        expect.objectContaining({ suburb: "Reservoir" }),
      );
    });
    expect(assignMutate).not.toHaveBeenCalled();
  });

  it("stages new family until save changes", async () => {
    updateMutate.mockResolvedValue({});
    assignMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    fireEvent.change(
      screen.getByPlaceholderText("Suburb for new one-person household"),
      {
        target: { value: "Broadmeadows" },
      },
    );
    fireEvent.click(screen.getByRole("button", { name: /New family/ }));

    expect(assignMutate).not.toHaveBeenCalled();
    expect(screen.getByText(/New family · Broadmeadows/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await vi.waitFor(() => {
      expect(assignMutate).toHaveBeenCalledWith({
        suburb: "Broadmeadows",
        state: "VIC",
      });
    });
  });

  it.each([
    ["ACTIVE", "Active"],
    ["INACTIVE", "Inactive"],
    ["LEFT_COUNTRY", "Left country"],
    ["OPTOUT", "Opted out"],
    ["MOVED_INTERSTATE", "Moved interstate"],
    ["UNREACHABLE_BY_PHONE", "Unreachable by phone"],
  ])("submits the approved %s Sangat status", async (value, label) => {
    updateMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    const status = screen.getByLabelText(/^Status/);
    expect(
      Array.from(status.querySelectorAll("option")).map((option) => [
        option.value,
        option.textContent,
      ]),
    ).toContainEqual([value, label]);
    fireEvent.change(status, { target: { value } });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: value }),
      );
    });
    cleanup();
  });

  it("requires Pipeline fields when waitlist is selected", async () => {
    updateMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    fireEvent.click(
      screen.getByRole("checkbox", { name: /on the seva waitlist/i }),
    );
    expect(screen.getByText("Pipeline details")).toBeInTheDocument();
    expect(screen.queryByText("Email")).not.toBeInTheDocument();
    expect(
      screen.getByLabelText(/Birth year/).closest("label"),
    ).toHaveTextContent("*");
    expect(
      screen.getByLabelText(/Current occupation/).closest("label"),
    ).toHaveTextContent("*");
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

    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenCalledWith(
        expect.objectContaining({
          waitlist: {
            on_waitlist: true,
            birth_year: 1990,
            current_occupation: "Engineer",
          },
        }),
      );
    });
  });

  it("allows Active-Seva people to activate the waitlist without Pipeline fields", async () => {
    updateMutate.mockResolvedValue({});
    render(<EditSangatPage />);
    fireEvent.click(
      screen.getByRole("checkbox", { name: /on the seva waitlist/i }),
    );
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));
    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenCalled();
    });
  });

  it("does not overwrite existing Pipeline fields for unrelated Sangat edits", async () => {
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
    updateMutate.mockResolvedValue({});
    render(<EditSangatPage />);

    fireEvent.change(screen.getByDisplayValue("Aditi"), {
      target: { value: "Aditi updated" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    await vi.waitFor(() => {
      expect(updateMutate).toHaveBeenCalledWith(
        expect.objectContaining({
          first_name: "Aditi updated",
          waitlist: { on_waitlist: true },
        }),
      );
    });
  });
});

describe("Sangat edit centre change household warning", () => {
  const WARNING = /takes them out of this household/i;

  const shared = {
    ...baseSangat,
    centre_id: "centre-1",
    family_id: "family-1",
    family_label: "Shah",
    // household lists the OTHER members; familyItemFromSangat prepends the
    // person being edited.
    household: [
      {
        id: "sangat-2",
        first_name: "Rohan",
        last_name: "Shah",
        is_sevadar: false,
      },
    ],
  };

  it("warns only once a shared household is actually at stake", () => {
    useSangat.mockReturnValue({ isLoading: false, data: shared });
    render(<EditSangatPage />);

    expect(screen.queryByText(WARNING)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /change centre/i }));
    expect(screen.getByText(WARNING)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /change centre/i }));
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument();
  });

  it("stays quiet for a household the person has to themselves", () => {
    useSangat.mockReturnValue({
      isLoading: false,
      data: { ...shared, household: [] },
    });
    render(<EditSangatPage />);

    fireEvent.click(screen.getByRole("checkbox", { name: /change centre/i }));
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument();
  });
});
