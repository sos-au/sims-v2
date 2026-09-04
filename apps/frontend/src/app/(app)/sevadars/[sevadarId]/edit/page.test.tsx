import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
    expect(
      screen.getByRole("button", { name: "Save changes" }),
    ).toBeDisabled();
    expect(mocks.updateMutate).not.toHaveBeenCalled();
  });
});
