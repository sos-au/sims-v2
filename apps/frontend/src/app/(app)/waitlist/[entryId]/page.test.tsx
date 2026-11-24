import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import WaitlistDetailPage from "./page";

const { useWaitlistEntry } = vi.hoisted(() => ({
  useWaitlistEntry: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ entryId: "entry-1" }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ canInCentre: () => false }),
}));

vi.mock("@/lib/waitlist-api", () => ({
  useWaitlistEntry,
  useUpdateWaitlistEntry: () => ({ mutate: vi.fn(), isPending: false }),
  useCallers: () => ({ data: [] }),
  useLogContactAttempt: () => ({ mutate: vi.fn(), isPending: false }),
}));

const baseEntry = {
  id: "entry-1",
  sangat_id: "sangat-1",
  sangat_human_ref: null,
  waitlist_type_code: null,
  centre_id: "centre-1",
  position: 1,
  status: "WAITING",
  wednesday_available: null,
  transport_mode: null,
  has_family_dependent: null,
  family_arrangement: null,
  planned_leave_6m: null,
  original_waitlisted_at: "2026-11-01T00:00:00Z",
  is_available: null,
  notes: null,
  removed_at: null,
  first_name: "Aditi",
  last_name: "Shah",
  gender: "FEMALE",
  mobile: null,
  email: null,
  suburb: "Glenroy",
  birth_year: 1990,
  contact_preference: null,
  photo_url: null,
  assigned_caller: null,
  contact_attempts: [],
  allocation: null,
};

function renderWith(overrides: Record<string, unknown>) {
  useWaitlistEntry.mockReturnValue({
    data: { ...baseEntry, ...overrides },
    isLoading: false,
    isError: false,
  });
  render(<WaitlistDetailPage />);
}

afterEach(() => {
  cleanup();
  useWaitlistEntry.mockReset();
});

describe("WaitlistDetailPage sevadar action", () => {
  it("links a Pipeline person to their existing record", () => {
    renderWith({ is_sevadar: false, sevadar_id: "sevadar-1" });

    expect(
      screen.getByRole("link", { name: /Pipeline profile/ }),
    ).toHaveAttribute(
      "href",
      "/sevadars/sevadar-1?from=%2Fwaitlist%2Fentry-1&fromLabel=Waitlist",
    );
  });

  it("links an active sevadar to their Sevadar profile", () => {
    renderWith({ is_sevadar: true, sevadar_id: "sevadar-1" });

    expect(
      screen.getByRole("link", { name: /Sevadar profile/ }),
    ).toBeInTheDocument();
  });

  it("shows no profile link when the person has no sevadar record", () => {
    renderWith({ is_sevadar: false, sevadar_id: null });

    expect(
      screen.queryByRole("link", { name: /(Sevadar|Pipeline) profile/ }),
    ).toBeNull();
  });
});
