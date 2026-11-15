import type { ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SevadarDetail } from "@/lib/api-types";
import EditSevadarPage from "./page";

const mocks = vi.hoisted(() => ({
  updateMutate: vi.fn(),
  useSevadar: vi.fn(),
  useLanguageCatalog: vi.fn(),
  useCertTypeCatalog: vi.fn(),
}));

vi.mock("next/link", () => ({
  default: ({ children, ...props }: { children: ReactNode }) => (
    <a {...props}>{children}</a>
  ),
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ sevadarId: "sevadar-1" }),
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("sonner", () => ({
  toast: { error: vi.fn() },
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: {
      id: "centre-1",
      name: "Melbourne",
      timezone: "Australia/Melbourne",
    },
    centres: [
      { id: "centre-1", name: "Melbourne", timezone: "Australia/Melbourne" },
      { id: "centre-2", name: "Sydney", timezone: "Australia/Sydney" },
    ],
  }),
}));

vi.mock("@/components/icon", () => ({
  Icon: () => null,
}));

vi.mock("@/components/sevadars/sevadar-contact-fields", () => ({
  SevadarContactFields: () => null,
}));

vi.mock("@/lib/api", () => ({
  fileUrl: (path: string) => path,
}));

vi.mock("@/lib/certificate-evidence-api", () => ({
  useUploadCertificateEvidence: () => ({ mutateAsync: vi.fn() }),
}));

vi.mock("@/lib/sangat-api", () => ({
  useFamilies: () => ({ data: undefined, isLoading: false }),
}));

vi.mock("@/lib/family-utils", () => ({
  familyOptionLabel: () => "",
}));

vi.mock("@/lib/people-api", () => ({
  useSevadar: mocks.useSevadar,
  useUpdateSevadar: () => ({
    mutateAsync: mocks.updateMutate,
    isPending: false,
  }),
  useLanguageCatalog: mocks.useLanguageCatalog,
  useCertTypeCatalog: mocks.useCertTypeCatalog,
}));

const baseSevadar = {
  id: "sevadar-1",
  centre_id: "centre-1",
  sangat_id: "sangat-1",
  first_name: "Harpreet",
  last_name: "Kaur",
  gender: "FEMALE",
  certificates: [],
  emergency_contacts: [],
  has_previous_qr_code: false,
  induction_completed: false,
  on_waitlist: false,
  is_initiated: false,
  languages: ["Gujarati", "French"],
  missing_required_documents: [],
  profile_kind: "PERMANENT",
  seva_history: [],
  status: "Active",
} as SevadarDetail;

beforeEach(() => {
  mocks.useSevadar.mockReturnValue({ isLoading: false, data: baseSevadar });
  mocks.useLanguageCatalog.mockReturnValue({
    data: undefined,
    isLoading: false,
    isError: true,
  });
  mocks.useCertTypeCatalog.mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Sevadar edit language catalogue failure", () => {
  it("blocks saving while the language catalogue is unavailable", () => {
    render(<EditSevadarPage />);

    expect(
      screen.getByText("Could not load languages. Refresh and try again."),
    ).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    fireEvent.click(save);
    expect(mocks.updateMutate).not.toHaveBeenCalled();
  });

  it("blocks saving when the language catalogue is empty", () => {
    mocks.useLanguageCatalog.mockReturnValue({
      data: [],
      isLoading: false,
      isError: false,
    });
    render(<EditSevadarPage />);

    expect(
      screen.getByText(
        "No languages in the catalogue yet. Seed reference data, then refresh.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    expect(mocks.updateMutate).not.toHaveBeenCalled();
  });
});

describe("Sevadar edit status errors", () => {
  it("shows the status API error beside the status field", async () => {
    mocks.useLanguageCatalog.mockReturnValue({
      data: [{ id: "lang-1", name: "Gujarati" }],
      isLoading: false,
      isError: false,
    });
    mocks.updateMutate.mockRejectedValue({
      response: {
        data: {
          detail:
            "This sevadar is checked in. Check the sevadar out before you change the status.",
        },
      },
    });
    render(<EditSevadarPage />);

    fireEvent.change(screen.getByDisplayValue("Active"), {
      target: { value: "Closed" },
    });
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).not.toBeDisabled();
    fireEvent.click(save);
    await waitFor(() =>
      expect(
        screen.getByText(
          "This sevadar is checked in. Check the sevadar out before you change the status.",
          { selector: "#sevadar-status-error" },
        ),
      ).toBeInTheDocument(),
    );
    const status = screen.getByDisplayValue("Closed");
    expect(status.closest("label")).toHaveTextContent(
      "This sevadar is checked in. Check the sevadar out before you change the status.",
    );
    expect(mocks.updateMutate).toHaveBeenCalled();
  });
});

describe("Sevadar edit certificate scan", () => {
  it("uses the standard upload action label for a new certificate", async () => {
    const user = userEvent.setup({ delay: null });
    mocks.useCertTypeCatalog.mockReturnValue({
      data: [{ id: "cert-type-1", name: "First Aid" }],
      isLoading: false,
      isError: false,
    });
    render(<EditSevadarPage />);

    await user.click(screen.getByRole("button", { name: "Add certificate" }));

    expect(
      screen.getByRole("button", { name: "Upload scan" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Choose" }),
    ).not.toBeInTheDocument();
  });
});

describe("Sevadar edit certificate comment", () => {
  it("shows the saved comment and sends an edited one", async () => {
    const user = userEvent.setup({ delay: null });
    mocks.useLanguageCatalog.mockReturnValue({
      data: [{ id: "lang-1", name: "Gujarati" }],
      isLoading: false,
      isError: false,
    });
    mocks.useCertTypeCatalog.mockReturnValue({
      data: [{ id: "cert-type-1", name: "Heavy Vehicle" }],
      isLoading: false,
      isError: false,
    });
    mocks.useSevadar.mockReturnValue({
      isLoading: false,
      data: {
        ...baseSevadar,
        title: "Mrs",
        birth_year: 1980,
        mobile: "+61400000000",
        email: "harpreet@example.org",
        current_occupation: "Teacher",
        certificates: [
          {
            id: "cert-1",
            certificate_type_id: "cert-type-1",
            name: "Heavy Vehicle",
            comment: "Class HR",
            manually_verified: false,
            has_evidence: false,
            review_status: "SIGHTED",
            status: "VALID",
          },
        ],
      } as SevadarDetail,
    });
    render(<EditSevadarPage />);

    const comment = screen.getByPlaceholderText("e.g. class or category");
    expect(comment).toHaveValue("Class HR");
    await user.clear(comment);
    await user.type(comment, "Class MC");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(mocks.updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        certificates: [expect.objectContaining({ comment: "Class MC" })],
      }),
    );
  });
});

describe("Sevadar edit centre change", () => {
  beforeEach(() => {
    // The default fixture fails the language catalogue and is an Active record
    // missing the fields activation demands, so neither would reach a save.
    // An empty catalogue also counts as unavailable and disables Save.
    mocks.useLanguageCatalog.mockReturnValue({
      data: [{ id: "lang-1", name: "Gujarati" }],
      isLoading: false,
      isError: false,
    });
    mocks.useSevadar.mockReturnValue({
      isLoading: false,
      data: {
        ...baseSevadar,
        title: "Mrs",
        birth_year: 1980,
        mobile: "+61400000000",
        email: "harpreet@example.org",
        current_occupation: "Teacher",
      } as SevadarDetail,
    });
  });

  const centreField = () =>
    screen.getByText("Centre").closest("label") as HTMLLabelElement;

  it("shows the current centre read-only until a change is requested", async () => {
    const user = userEvent.setup({ delay: null });
    render(<EditSevadarPage />);

    expect(centreField().querySelector("input")).toHaveValue("Melbourne");
    expect(centreField().querySelector("select")).toBeNull();

    await user.click(screen.getByRole("checkbox", { name: /change centre/i }));
    expect(centreField().querySelector("select")).toHaveValue("centre-1");
  });

  it("sends the chosen centre so the move reaches the shared service", async () => {
    const user = userEvent.setup({ delay: null });
    render(<EditSevadarPage />);

    await user.click(screen.getByRole("checkbox", { name: /change centre/i }));
    await user.selectOptions(
      centreField().querySelector("select")!,
      "centre-2",
    );
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(mocks.updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({ centre_id: "centre-2" }),
    );
  });

  it("sends no centre while the tick-box is clear", async () => {
    const user = userEvent.setup({ delay: null });
    render(<EditSevadarPage />);

    await user.click(screen.getByRole("button", { name: "Save changes" }));

    // Absent rather than null, so the backend never treats an ordinary edit as
    // a move.
    expect(mocks.updateMutate).toHaveBeenCalledTimes(1);
    expect(mocks.updateMutate.mock.calls[0][0]).not.toHaveProperty("centre_id");
  });
});

describe("Sevadar edit household address", () => {
  it("shows the household postcode read-only beside the suburb", () => {
    mocks.useSevadar.mockReturnValue({
      isLoading: false,
      data: { ...baseSevadar, suburb: "Glenroy", postcode: "3046" },
    });
    render(<EditSevadarPage />);

    expect(screen.getByLabelText("Household suburb")).toHaveValue("Glenroy");
    const postcode = screen.getByLabelText("Postcode");
    expect(postcode).toHaveValue("3046");
    expect(postcode).toHaveAttribute("readonly");
  });
});
