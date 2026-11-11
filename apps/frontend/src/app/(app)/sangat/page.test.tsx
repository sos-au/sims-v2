import type { ReactNode } from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import SangatPage from "./page";

const navigation = vi.hoisted(() => ({
  searchParams: new URLSearchParams(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => navigation.searchParams,
}));

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: {
    href: string;
    children: ReactNode;
  }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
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
  FAMILY_PHONE_TREE_ATTACHED: "PHONE_TREE_ATTACHED",
  useDeleteFamily: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadFamilyPhoneTree: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteFamilyPhoneTree: () => ({ mutate: vi.fn(), isPending: false }),
  SANGAT_STATUS_LABELS: { ACTIVE: "Active" },
  SANGAT_STATUS_OPTIONS: [{ value: "ACTIVE", label: "Active" }],
  useFamilies: () => ({
    data: [
      {
        id: "family-1",
        human_ref: "FAM-MEL-000001",
        suburb: "Glenroy",
        sangat_count: 2,
        sevadar_count: 1,
        sangats: [
          {
            id: "sangat-sv",
            first_name: "Ravi",
            last_name: "Patel",
            mobile: "0491570006",
            is_sevadar: true,
            sevadar_id: "sevadar-1",
          },
          {
            id: "sangat-only",
            first_name: "Meera",
            last_name: "Patel",
            mobile: "0491570007",
            is_sevadar: false,
            sevadar_id: null,
          },
        ],
      },
    ],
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

  it("links every household member to their sangat profile and shows phones", async () => {
    const user = userEvent.setup({ delay: null });
    render(<SangatPage />);

    await user.click(screen.getByRole("button", { name: "Households" }));

    expect(screen.getByRole("link", { name: "Ravi Patel" })).toHaveAttribute(
      "href",
      "/sangat/sangat-sv",
    );
    expect(screen.getByRole("link", { name: "Meera Patel" })).toHaveAttribute(
      "href",
      "/sangat/sangat-only",
    );
    expect(screen.getByText("0491 570 006")).toBeInTheDocument();
    expect(screen.getByText("0491 570 007")).toBeInTheDocument();
  });

  it("opens on the Households tab when linked back from a household", () => {
    navigation.searchParams = new URLSearchParams("view=households");
    try {
      render(<SangatPage />);

      expect(screen.getByRole("button", { name: "Households" })).toHaveClass(
        "on",
      );
      expect(screen.getByRole("link", { name: "Ravi Patel" })).toBeVisible();
    } finally {
      navigation.searchParams = new URLSearchParams();
    }
  });
});
