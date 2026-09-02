import type { ReactNode } from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import SangatPage from "./page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "centre-1", name: "Melbourne", state: "VIC" },
    centreId: "centre-1",
  }),
}));
vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/icon", () => ({
  Icon: () => null,
}));

vi.mock("@/components/primitives", () => ({
  Avatar: () => null,
  Badge: ({ children }: { children: ReactNode }) => <>{children}</>,
  GenderTag: () => null,
  fullName: (firstName: string, lastName: string) => `${firstName} ${lastName}`,
}));

vi.mock("@/components/pagination", () => ({
  Pagination: () => null,
}));

vi.mock("@/components/filter-select", () => ({
  FilterSelect: () => null,
}));

vi.mock("@/components/filter-combobox", () => ({
  FilterCombobox: () => null,
}));

vi.mock("@/lib/sangat-api", () => ({
  downloadFamilyListCsv: vi.fn(),
  downloadSelectedSangatCsv: vi.fn(),
  downloadSangatListCsv: vi.fn(),
  SANGAT_STATUS_LABELS: { ACTIVE: "Active" },
  SANGAT_STATUS_OPTIONS: [{ value: "ACTIVE", label: "Active" }],
  useFamilies: () => ({
    data: [],
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
  }),
  useFamilySuburbs: () => ({ data: ["Glenroy"] }),
  useSangats: () => ({
    data: {
      total: 1,
      items: [
        {
          id: "sangat-1",
          first_name: "Aditi",
          last_name: "Shah",
          gender: "F",
          mobile: "0491570001",
          status: "ACTIVE",
          is_sevadar: false,
          seva_area: null,
          human_ref: "SG-0001",
          family_label: "Shah",
          suburb: "Glenroy",
          photo_url: null,
        },
      ],
    },
    isLoading: false,
    isFetching: false,
  }),
}));

afterEach(() => cleanup());

describe("Sangat list", () => {
  it("keeps suburb and phone values under their matching headers", () => {
    render(<SangatPage />);

    const table = screen.getByRole("table");
    expect(
      within(table).getByRole("columnheader", { name: "Suburb" }),
    ).toBeInTheDocument();
    expect(
      within(table).getByRole("columnheader", { name: "Phone" }),
    ).toBeInTheDocument();

    const cells = within(table).getAllByRole("cell");
    expect(cells[4]).toHaveTextContent("Glenroy");
    expect(cells[5]).toHaveTextContent("0491 570 001");
  });
});
