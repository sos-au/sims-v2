import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import EditSangatPage from "./page";

const mutate = vi.fn();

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
  useSangat: () => ({
    isLoading: false,
    data: {
      id: "sangat-1",
      first_name: "Aditi",
      last_name: "Shah",
      middle_name: null,
      title: null,
      gender: "F",
      mobile: "+61491570001",
      alt_phone: null,
      email: "aditi@example.invalid",
      status: "ACTIVE",
      contact_preference: "UNSPECIFIED",
      comments: null,
      birth_year: 1985,
      current_occupation: null,
      on_waitlist: false,
      household: [],
      family_id: null,
      family_label: null,
      suburb: "Glenroy",
      photo_url: null,
    },
  }),
  useUpdateSangat: () => ({ mutate }),
  useFamilies: () => ({ data: [] }),
  useAssignFamily: () => ({ mutate, isPending: false }),
}));

vi.mock("@/lib/people-api", () => ({
  useUploadSangatPhoto: () => ({ mutate, isPending: false }),
}));

vi.mock("@/components/suburb-input", () => ({
  SuburbInput: (props: { placeholder?: string }) => (
    <input placeholder={props.placeholder} />
  ),
}));

vi.mock("@/components/sevadars/headshot-editor", () => ({
  HeadshotEditor: ({
    name,
    children,
  }: {
    name: string;
    children: ReactNode;
  }) => (
    <button type="button" aria-label={`Change photo for ${name}`}>
      {children}
    </button>
  ),
}));

afterEach(() => {
  vi.clearAllMocks();
});

describe("Sangat edit photo control", () => {
  it("exposes the crop-aware photo upload trigger in the form", () => {
    render(<EditSangatPage />);

    expect(
      screen.getByRole("button", { name: "Change photo for Aditi Shah" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Profile photo")).toBeInTheDocument();
    expect(screen.getByText(/adjust the 4:5 crop/)).toBeInTheDocument();
  });
});
