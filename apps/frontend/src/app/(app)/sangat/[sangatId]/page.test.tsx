import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import SangatProfilePage from "./page";

const { useSangat } = vi.hoisted(() => ({ useSangat: vi.fn() }));

vi.mock("next/navigation", () => ({
  useParams: () => ({ sangatId: "sangat-1" }),
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centreId: "centre-1" }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ canInCentre: () => false }),
}));

vi.mock("@/lib/sangat-api", () => ({
  useSangat,
  useAssignFamily: () => ({ mutate: vi.fn(), isPending: false }),
  SANGAT_STATUS_LABELS: { ACTIVE: "Active" },
}));

vi.mock("@/components/families/phone-tree-upload", () => ({
  PhoneTreeUpload: () => null,
}));

vi.mock("@/components/families/family-search-combobox", () => ({
  FamilySearchCombobox: () => null,
}));

vi.mock("@/components/person-delete-dialog", () => ({
  default: () => null,
}));

const baseSangat = {
  id: "sangat-1",
  centre_id: "centre-1",
  human_ref: "SAN-MEL-000001",
  first_name: "Aditi",
  last_name: "Shah",
  middle_name: null,
  preferred_name: null,
  title: "MS",
  gender: "FEMALE",
  mobile: null,
  alt_phone: null,
  status: "ACTIVE",
  contact_preference: "UNSPECIFIED",
  comments: null,
  suburb: "Glenroy",
  postcode: null,
  household: [],
  family_id: null,
  family_label: null,
  on_waitlist: false,
  waitlist_entry_id: null,
  photo_url: null,
  phone_tree: null,
  seva_area: null,
  sevadar_human_ref: null,
};

function renderWith(overrides: Record<string, unknown>) {
  useSangat.mockReturnValue({
    data: { ...baseSangat, ...overrides },
    isLoading: false,
    isError: false,
  });
  render(<SangatProfilePage />);
}

afterEach(() => {
  cleanup();
  useSangat.mockReset();
});

describe("SangatProfilePage sevadar action", () => {
  it("offers Create sevadar when the person has no sevadar record", () => {
    renderWith({ is_sevadar: false, sevadar_id: null, sevadar: null });

    expect(
      screen.getByRole("link", { name: /Create sevadar/ }),
    ).toHaveAttribute("href", "/sevadars/new?sangat_id=sangat-1");
    expect(screen.queryByRole("link", { name: /profile$/ })).toBeNull();
  });

  it("links a Pipeline person to their existing record, not Create sevadar", () => {
    renderWith({
      is_sevadar: false,
      on_waitlist: true,
      sevadar_id: "sevadar-1",
      sevadar: {
        id: "sevadar-1",
        status: "Pipeline",
        has_active_seva: false,
        birth_year: 1990,
        current_occupation: "Nurse",
      },
    });

    expect(screen.queryByRole("link", { name: /Create sevadar/ })).toBeNull();
    expect(
      screen.getByRole("link", { name: /Pipeline profile/ }),
    ).toHaveAttribute("href", "/sevadars/sevadar-1");
  });

  it("links an active sevadar to their Sevadar profile", () => {
    renderWith({
      is_sevadar: true,
      sevadar_id: "sevadar-1",
      sevadar: {
        id: "sevadar-1",
        status: "Active",
        has_active_seva: true,
        birth_year: 1990,
        current_occupation: "Nurse",
      },
    });

    expect(screen.queryByRole("link", { name: /Create sevadar/ })).toBeNull();
    expect(
      screen.getByRole("link", { name: /Sevadar profile/ }),
    ).toHaveAttribute("href", "/sevadars/sevadar-1");
  });
});

describe("SangatProfilePage address", () => {
  it("shows the postcode next to the suburb", () => {
    renderWith({
      suburb: "Glenroy",
      postcode: "3046",
      is_sevadar: false,
      sevadar_id: null,
      sevadar: null,
    });

    const suburb = screen.getByText("Suburb").parentElement;
    const postcode = screen.getByText("Postcode").parentElement;
    expect(suburb).toHaveTextContent("Glenroy");
    expect(postcode).toHaveTextContent("3046");
    expect(suburb?.nextElementSibling).toBe(postcode);
  });
});

describe("SangatProfilePage household link", () => {
  it("links the household title to the family page", () => {
    renderWith({
      family_id: "family-1",
      family_label: "FAM-MEL-000001",
      is_sevadar: false,
      sevadar_id: null,
      sevadar: null,
    });

    // Only the Household section heading links; the line under the name is text.
    expect(
      screen.getByRole("link", { name: /FAM-MEL-000001/ }),
    ).toHaveAttribute("href", "/families/family-1");
  });

  it("shows the household title as text when there is no family", () => {
    renderWith({ is_sevadar: false, sevadar_id: null, sevadar: null });

    expect(screen.queryByRole("link", { name: /FAM-/ })).toBeNull();
  });
});

describe("SangatProfilePage summary line", () => {
  it("shows only the Sangat ID under the name", () => {
    renderWith({
      family_id: "family-1",
      family_label: "FAM-MEL-000001",
      suburb: "Glenroy",
      is_sevadar: false,
      sevadar_id: null,
      sevadar: null,
    });

    const meta = document.querySelector(".sangat-profile-meta");
    expect(meta).toHaveTextContent(/^Sangat ID [^·]+$/);
    expect(meta).not.toHaveTextContent("FAM-MEL-000001");
    expect(meta).not.toHaveTextContent("Glenroy");
  });
});
