import type { CSSProperties, ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import WaitlistPage from "./page";

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  useWaitlist: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: {
      id: "centre-1",
      name: "Melbourne",
      timezone: "Australia/Melbourne",
    },
    centreId: "centre-1",
  }),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/icon", () => ({
  Icon: ({ name }: { name: string }) => <span aria-hidden>{name}</span>,
}));

vi.mock("@/components/primitives", () => ({
  Avatar: () => null,
  Badge: ({
    children,
    style,
  }: {
    children: ReactNode;
    style?: CSSProperties;
  }) => (
    <span className="badge" style={style}>
      {children}
    </span>
  ),
  Field: ({ children }: { children: ReactNode }) => <>{children}</>,
  GenderTag: () => null,
  fullName: (firstName: string, lastName: string) => `${firstName} ${lastName}`,
  inputStyle: {},
}));

vi.mock("@/components/pagination", () => ({
  Pagination: () => null,
}));

vi.mock("@/components/waitlist/assign-to-rotation-modal", () => ({
  AssignToRotationModal: () => null,
}));

vi.mock("@/lib/api", () => ({
  fileUrl: (value: string | null) => value,
}));

vi.mock("@/lib/people-api", () => ({
  downloadWaitlistListCsv: vi.fn(),
  useWaitlist: mocks.useWaitlist,
}));

vi.mock("@/lib/waitlist-api", () => ({
  useBulkAssignCaller: () => ({ isPending: false, mutate: vi.fn() }),
  useBulkUpdateContactPreference: () => ({ isPending: false, mutate: vi.fn() }),
  useCallers: () => ({ data: [] }),
  useUpdateWaitlistEntry: () => ({ isPending: false, mutate: vi.fn() }),
  useWaitlistEntry: () => ({ data: undefined, isLoading: false }),
}));

vi.mock("@/lib/utils", async (importOriginal) => importOriginal());

vi.mock("@/lib/with-totp-step-up", () => ({
  withTotpStepUp: (action: () => Promise<void>) => action(),
}));

vi.mock("sonner", () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}));

const waitlistEntry = {
  id: "entry-1",
  first_name: "Aditi",
  last_name: "Shah",
  gender: "F",
  photo_url: null,
  position: 1,
  suburb: "Glenroy",
  original_waitlisted_at: "2026-09-01T00:00:00Z",
  wednesday_available: true,
  is_available: true,
  transport_mode: "OWN_CAR",
  contact_preference: "YES",
  contact_count: 0,
  status: "WAITING",
  assigned_caller: null,
  allocation: null,
};

function renderWaitlist(entry: typeof waitlistEntry = waitlistEntry) {
  mocks.useWaitlist.mockReturnValue({
    data: { total: 1, items: [entry], years: [] },
    isLoading: false,
    isFetching: false,
  });
  render(<WaitlistPage />);
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Waitlist list", () => {
  it("opens the dedicated detail page when a row is clicked", () => {
    renderWaitlist();

    fireEvent.click(screen.getByRole("row", { name: /Aditi Shah/ }));

    expect(mocks.push).toHaveBeenCalledWith("/waitlist/entry-1");
  });

  it("keeps the row edit action from navigating to the detail page", () => {
    renderWaitlist();

    fireEvent.click(screen.getByRole("button", { name: "Edit Aditi Shah" }));

    expect(mocks.push).not.toHaveBeenCalled();
    expect(screen.getByText("Change waitlist")).toBeInTheDocument();
  });

  it("shows the date added in the database centre zone, not the browser's", () => {
    // 07:00 on 1 Nov in Melbourne is 31 Oct in UTC and in Los Angeles.
    renderWaitlist({
      ...waitlistEntry,
      original_waitlisted_at: "2026-10-31T20:00:00Z",
    });

    expect(screen.getByText("01 Nov 2026")).toBeInTheDocument();
  });

  it("names the transport in plain words", () => {
    renderWaitlist({ ...waitlistEntry, transport_mode: "PUBLIC" });

    expect(screen.getByText("Public transport")).toBeInTheDocument();
    expect(screen.getByText("Public transport").closest("td")).toHaveClass(
      "whitespace-nowrap",
    );
    expect(screen.queryByText("PUBLIC")).not.toBeInTheDocument();
  });

  it("shows the cycle badge under the name at the 13px floor", () => {
    renderWaitlist({
      ...waitlistEntry,
      allocation: {
        cycle_name: "Melbourne Satsang 2026",
        cycle_status: "ACTIVE",
      },
    } as unknown as typeof waitlistEntry);

    const badge = screen
      .getByText("Already in Melbourne Satsang 2026")
      .closest(".badge");
    expect(badge).toHaveStyle({ fontSize: "13px", whiteSpace: "normal" });
    expect(badge?.parentElement).toHaveTextContent(/^Aditi Shah/);
    expect(badge?.previousElementSibling).toHaveTextContent("Aditi Shah");
  });

  it("says 1 result, not 1 results", () => {
    renderWaitlist();

    expect(screen.getByText("1 result")).toBeInTheDocument();
  });

  it("keeps dates on one line and the table in its scroll area", () => {
    renderWaitlist();

    const added = screen.getByText("01 Sep 2026");
    expect(added.closest("td")).toHaveClass("whitespace-nowrap");
    expect(screen.getByRole("table").closest(".scroll-cue")).not.toBeNull();
  });
});
