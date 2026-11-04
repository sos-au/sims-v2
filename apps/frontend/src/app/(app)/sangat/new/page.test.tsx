import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AddSangatPage from "./page";

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  families: [] as unknown[],
}));

const NEW_FAMILY_SUBURB = "Suburb for new one-person household";

const craigieburnFamily = {
  id: "family-2",
  centre_id: "centre-1",
  suburb: "Craigieburn",
  sangat_count: 2,
  sevadar_count: 0,
  human_ref: "FAM-HBA-000002",
  sangats: [
    { id: "s-2", first_name: "Ravi", last_name: "Patel", is_sevadar: false },
  ],
};

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "centre-1", name: "Melbourne", state: "VIC" },
    centreId: "centre-1",
    centres: [
      { id: "centre-1", name: "Melbourne", state: "VIC" },
      { id: "centre-2", name: "Sydney", state: "NSW" },
    ],
  }),
}));

vi.mock("@/lib/sangat-api", () => ({
  useCreateSangat: () => ({ mutate: mocks.create, isPending: false }),
  useFamilies: () => ({
    data: mocks.families,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
  }),
  uploadFamilyPhoneTree: vi.fn(),
}));

vi.mock("@/components/suburb-input", () => ({
  SuburbInput: (props: {
    value: string;
    onChange: (value: string) => void;
    placeholder?: string;
  }) => (
    <input
      value={props.value}
      onChange={(event) => props.onChange(event.target.value)}
      placeholder={props.placeholder}
    />
  ),
}));

afterEach(() => cleanup());
beforeEach(() => {
  mocks.create.mockReset();
  mocks.families = [];
});

describe("Sangat creation form", () => {
  it("offers phone-tree form upload but no member photo upload", () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    expect(screen.getByText("Phone-tree form")).toBeInTheDocument();
    expect(
      screen.getByText("Optional. Uploaded when you save this person."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/profile photo/i)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /change photo/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Email")).not.toBeInTheDocument();
    expect(screen.queryByText("Birth year")).not.toBeInTheDocument();
    expect(screen.queryByText("Current occupation")).not.toBeInTheDocument();
  });

  it("enables save after first name and suburb are provided", async () => {
    const user = userEvent.setup({ delay: null });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    const save = screen.getByRole("button", { name: "Create Sangat Person" });
    expect(save).toBeDisabled();
    const firstName = screen
      .getByText("First name")
      .closest("label")
      ?.querySelector("input");
    const suburb = screen.getByPlaceholderText(NEW_FAMILY_SUBURB);
    expect(firstName).not.toBeNull();
    expect(suburb).not.toBeNull();
    const lastName = screen
      .getByText(/^Family name/)
      .closest("label")
      ?.querySelector("input");
    expect(lastName).not.toBeNull();
    await user.type(firstName as HTMLInputElement, "Amar");
    await user.type(lastName as HTMLInputElement, "Singh");
    await user.type(screen.getByLabelText("Preferred name"), "Amu");
    await user.selectOptions(screen.getByLabelText(/^Title/), "MR");
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(suburb as HTMLInputElement, "Beas");
    expect(save).toBeEnabled();
    await user.click(save);

    expect(mocks.create).toHaveBeenCalledWith(
      expect.objectContaining({
        first_name: "Amar",
        last_name: "Singh",
        preferred_name: "Amu",
        title: "MR",
        gender: "MALE",
        family: { suburb: "Beas" },
      }),
      expect.any(Object),
    );
  }, 15_000);

  it("shows and submits Pipeline fields only when waitlist is selected", async () => {
    const user = userEvent.setup({ delay: null });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    await user.type(
      screen
        .getByText(/^First name/)
        .closest("label")!
        .querySelector("input")!,
      "Amar",
    );
    await user.type(
      screen
        .getByText(/^Family name/)
        .closest("label")!
        .querySelector("input")!,
      "Singh",
    );
    await user.selectOptions(screen.getByLabelText(/^Title/), "MR");
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(screen.getByPlaceholderText(NEW_FAMILY_SUBURB), "Beas");
    await user.click(
      screen.getByRole("checkbox", { name: /add to seva waitlist/i }),
    );
    expect(screen.getByText("Pipeline details")).toBeInTheDocument();
    expect(screen.queryByText("Email")).not.toBeInTheDocument();
    expect(
      screen.getByLabelText(/Birth year/).closest("label"),
    ).toHaveTextContent("*");
    expect(
      screen.getByLabelText(/Current occupation/).closest("label"),
    ).toHaveTextContent("*");
    expect(
      screen.getByRole("button", { name: "Create Sangat Person" }),
    ).toBeDisabled();

    await user.selectOptions(screen.getByLabelText(/Birth year/), "1990");
    await user.type(
      screen
        .getByText("Current occupation")
        .closest("label")!
        .querySelector("input")!,
      "Engineer",
    );
    expect(
      screen.getByRole("button", { name: "Create Sangat Person" }),
    ).toBeEnabled();
    await user.click(
      screen.getByRole("button", { name: "Create Sangat Person" }),
    );

    expect(mocks.create).toHaveBeenCalledWith(
      expect.objectContaining({
        waitlist: {
          on_waitlist: true,
          birth_year: 1990,
          current_occupation: "Engineer",
        },
      }),
      expect.any(Object),
    );
  }, 15_000);

  it("lets the operator remove a staged phone-tree form before save", async () => {
    const user = userEvent.setup({ delay: null });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    const file = new File(["phone tree"], "phone-tree.pdf", {
      type: "application/pdf",
    });
    const input = screen.getByLabelText("Upload household phone-tree form");
    await user.upload(input, file);

    expect(screen.getByText(/phone-tree\.pdf/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove" }));

    expect(screen.queryByText(/phone-tree\.pdf/)).not.toBeInTheDocument();
    expect(
      screen.getByText("Optional. Uploaded when you save this person."),
    ).toBeInTheDocument();
  });

  it("labels the join-family and new-family choices in order", () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    const joinLabel = screen.getByText("Join an existing family");
    const search = screen.getByRole("combobox", {
      name: "Find existing family",
    });
    const newLabel = screen.getByText(
      "Or select a suburb to assign this sangat member to a new family.",
    );
    const suburb = screen.getByPlaceholderText(NEW_FAMILY_SUBURB);

    const follows = Node.DOCUMENT_POSITION_FOLLOWING;
    expect(joinLabel.compareDocumentPosition(search) & follows).toBeTruthy();
    expect(search.compareDocumentPosition(newLabel) & follows).toBeTruthy();
    expect(newLabel.compareDocumentPosition(suburb) & follows).toBeTruthy();
    expect(screen.queryByLabelText("Family selection")).toBeNull();
  });

  it("joins an existing family picked from the search", async () => {
    mocks.families = [craigieburnFamily];
    const user = userEvent.setup({ delay: null });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    await user.type(
      screen
        .getByText(/^First name/)
        .closest("label")!
        .querySelector("input")!,
      "Amar",
    );
    await user.type(
      screen
        .getByText(/^Family name/)
        .closest("label")!
        .querySelector("input")!,
      "Singh",
    );
    await user.selectOptions(screen.getByLabelText(/^Title/), "MR");
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(screen.getByPlaceholderText(NEW_FAMILY_SUBURB), "Beas");
    await user.click(
      screen.getByRole("combobox", { name: "Find existing family" }),
    );
    // Role queries on the open listbox trip a jsdom computed-style bug.
    fireEvent.mouseDown(screen.getByText(/Ravi Patel · Craigieburn/));

    expect(screen.getByPlaceholderText(NEW_FAMILY_SUBURB)).toHaveValue("");
    await user.click(
      screen.getByRole("button", { name: "Create Sangat Person" }),
    );

    const body = mocks.create.mock.calls[0][0];
    expect(body.family_id).toBe("family-2");
    expect(body.family).toBeUndefined();
  }, 15_000);

  it("switches back to a new family when a suburb is entered", async () => {
    mocks.families = [craigieburnFamily];
    const user = userEvent.setup({ delay: null });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    await user.type(
      screen
        .getByText(/^First name/)
        .closest("label")!
        .querySelector("input")!,
      "Amar",
    );
    await user.type(
      screen
        .getByText(/^Family name/)
        .closest("label")!
        .querySelector("input")!,
      "Singh",
    );
    await user.selectOptions(screen.getByLabelText(/^Title/), "MR");
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.click(
      screen.getByRole("combobox", { name: "Find existing family" }),
    );
    // Role queries on the open listbox trip a jsdom computed-style bug.
    fireEvent.mouseDown(screen.getByText(/Ravi Patel · Craigieburn/));
    await user.type(screen.getByPlaceholderText(NEW_FAMILY_SUBURB), "Beas");

    expect(
      screen.getByRole("combobox", { name: "Find existing family" }),
    ).toHaveValue("");
    await user.click(
      screen.getByRole("button", { name: "Create Sangat Person" }),
    );

    const body = mocks.create.mock.calls[0][0];
    expect(body.family).toEqual({ suburb: "Beas" });
    expect(body.family_id).toBeUndefined();
  }, 15_000);

  it("creates the person in the active centre, with no centre control", async () => {
    const user = userEvent.setup({ delay: null });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    expect(screen.queryByText("Centre")).toBeNull();
    expect(
      screen.queryByRole("checkbox", { name: /change centre/i }),
    ).toBeNull();

    await user.type(
      screen
        .getByText(/^First name/)
        .closest("label")!
        .querySelector("input")!,
      "Amar",
    );
    await user.type(
      screen
        .getByText(/^Family name/)
        .closest("label")!
        .querySelector("input")!,
      "Singh",
    );
    await user.selectOptions(screen.getByLabelText(/^Title/), "MR");
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(screen.getByPlaceholderText(NEW_FAMILY_SUBURB), "Beas");
    await user.click(
      screen.getByRole("button", { name: "Create Sangat Person" }),
    );

    expect(mocks.create).toHaveBeenCalledWith(
      expect.objectContaining({ centre_id: "centre-1" }),
      expect.any(Object),
    );
  });
});
