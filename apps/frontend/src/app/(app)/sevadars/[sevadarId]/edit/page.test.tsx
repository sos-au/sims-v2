import type { ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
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
    centre: { id: "centre-1", timezone: "Australia/Melbourne" },
    centres: [{ id: "centre-1", timezone: "Australia/Melbourne" }],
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
