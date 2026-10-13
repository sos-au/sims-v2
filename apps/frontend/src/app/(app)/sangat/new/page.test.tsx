import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AddSangatPage from "./page";

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
}));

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
    data: [],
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
beforeEach(() => mocks.create.mockReset());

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

    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    const firstName = screen
      .getByText("First name")
      .closest("label")
      ?.querySelector("input");
    const suburb = screen
      .getByText("Suburb")
      .closest("label")
      ?.querySelector("input");
    expect(firstName).not.toBeNull();
    expect(suburb).not.toBeNull();
    const lastName = screen
      .getByText(/^Family name/)
      .closest("label")
      ?.querySelector("input");
    expect(lastName).not.toBeNull();
    await user.type(firstName as HTMLInputElement, "Amar");
    await user.type(lastName as HTMLInputElement, "Singh");
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(suburb as HTMLInputElement, "Beas");
    expect(save).toBeEnabled();
    await user.click(save);

    expect(mocks.create).toHaveBeenCalledWith(
      expect.objectContaining({
        first_name: "Amar",
        last_name: "Singh",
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
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(
      screen.getByText("Suburb").closest("label")!.querySelector("input")!,
      "Beas",
    );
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
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    await user.type(
      screen.getByText("Birth year").closest("label")!.querySelector("input")!,
      "1990",
    );
    await user.type(
      screen
        .getByText("Current occupation")
        .closest("label")!
        .querySelector("input")!,
      "Engineer",
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Save" }));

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
    const user = userEvent.setup();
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

  it("shows the destination centre read-only until a change is requested", async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AddSangatPage />
      </QueryClientProvider>,
    );

    const centreField = () =>
      screen.getByText("Centre").closest("label") as HTMLLabelElement;
    expect(centreField().querySelector("input")).toHaveValue("Melbourne");
    expect(centreField().querySelector("select")).toBeNull();

    await user.click(screen.getByRole("checkbox", { name: /change centre/i }));
    const select = centreField().querySelector("select");
    expect(select).not.toBeNull();
    expect(select).toHaveValue("centre-1");
    expect(
      Array.from((select as HTMLSelectElement).options).map((o) => o.text),
    ).toEqual(["Melbourne", "Sydney"]);
  });

  it("creates the person in the chosen centre, not the active one", async () => {
    const user = userEvent.setup();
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
    await user.selectOptions(screen.getByLabelText(/^Gender/), "MALE");
    await user.type(
      screen.getByText("Suburb").closest("label")!.querySelector("input")!,
      "Beas",
    );

    await user.click(screen.getByRole("checkbox", { name: /change centre/i }));
    await user.selectOptions(
      screen.getByText("Centre").closest("label")!.querySelector("select")!,
      "centre-2",
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(mocks.create).toHaveBeenCalledWith(
      expect.objectContaining({ centre_id: "centre-2" }),
      expect.any(Object),
    );
  });
});
