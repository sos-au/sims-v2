import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TourAllocationPage from "./page";
import type { TourAllocationWorkspace } from "@/lib/api-types";

const mock = vi.hoisted(() => ({
  me: vi.fn(),
  board: vi.fn(),
  change: vi.fn(),
  guests: vi.fn(),
  people: vi.fn(),
  confirm: vi.fn(),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({ useCurrentUser: mock.me }));
vi.mock("@/lib/tour-allocation-api", () => ({
  useTourAllocation: mock.board,
  useChangeTourAllocation: () => ({ mutateAsync: mock.change }),
}));
vi.mock("@/lib/tour-allocation-guests-api", () => ({
  guestPageSize: 20,
  useAllocationGuests: mock.guests,
  useGuestMatchOptions: mock.people,
  useMatchAllocationGuest: () => ({ mutateAsync: mock.confirm }),
}));
const user = {
  is_national: true,
  roles: ["NATIONAL_ADMIN"],
  national_permissions: ["tour_eoi.read", "tour.manage"],
};
function board(host = "melbourne"): TourAllocationWorkspace {
  return {
    events: [{ id: "e", name: "Test master tour", archived: false }],
    event_id: "e",
    configured_sources: [host],
    guest_feed_enabled: false,
    targets: [
      { id: "t", label: "Parking", required_count: 4, assigned_count: 0 },
      { id: "t2", label: "Hall", required_count: 1, assigned_count: 1 },
    ],
    candidates: ["a", "b"].map((key, i) => ({
      sevadar_id: key,
      identity_mode: "verified",
      submission_id: "s" + key,
      source_centre_name:
        host === "perth" ? "Perth" : i ? "Adelaide" : "Darwin",
      source_centre_id: key,
      external_reference_id: "123" + i,
      display_name: host === "perth" ? "WA " + key : "Person " + key,
      availability: i ? "yes" : "partial",
      unavailable_dates: i ? null : ["Sunday"],
      attendance_12m: 12,
      existing_seva: [],
      last_tour_seva: null,
    })),
    assignments: [],
  };
}
beforeEach(() => {
  vi.resetAllMocks();
  mock.me.mockReturnValue({ user, can: () => true });
  mock.board.mockImplementation((h: string) => ({ data: board(h) }));
  mock.guests.mockReturnValue({ data: { items: [], total: 0 } });
  mock.people.mockReturnValue({ data: [] });
});
afterEach(cleanup);
describe("Tour EOI allocation", () => {
  it.each([
    { ...user, is_national: false },
    { ...user, roles: ["CENTRE_ADMIN"] },
    { ...user, national_permissions: ["tour_eoi.read"] },
    { ...user, national_permissions: ["tour.manage"] },
  ])(
    "does not fetch a national roster without both permissions and admin role",
    (u) => {
      mock.me.mockReturnValue({ user: u, can: () => true });
      render(<TourAllocationPage />);
      expect(screen.getByText("No allocation access")).toBeVisible();
      expect(mock.board).not.toHaveBeenCalled();
      expect(mock.guests).not.toHaveBeenCalled();
    },
  );
  it("shows source, availability, history and incomplete feed warnings; changing hosts clears the selection", () => {
    render(<TourAllocationPage />);
    expect(
      screen.getByText(
        /Missing source configuration: adelaide, tasmania, darwin/,
      ),
    ).toBeVisible();
    expect(screen.getByText(/Guest sync is off/)).toBeVisible();
    const row = screen.getByText("Person a").closest("tr")!;
    expect(within(row).getByText("Darwin")).toBeVisible();
    expect(within(row).getByText("Unavailable: Sunday")).toBeVisible();
    fireEvent.click(within(row).getByText("Seva history"));
    expect(
      within(row).getByText("Attendance (last 12 months): 12"),
    ).toBeVisible();
    fireEvent.click(screen.getByLabelText("Select Person a"));
    expect(screen.getByText("Assign seva to 1 selected")).toBeVisible();
    fireEvent.change(screen.getByLabelText("Host tour"), {
      target: { value: "perth" },
    });
    expect(screen.getByText("WA a")).toBeVisible();
    expect(screen.queryByText("Person a")).toBeNull();
    expect(screen.queryByText("Assign seva to 1 selected")).toBeNull();
    expect(mock.change).not.toHaveBeenCalled();
  });
  it("sends selected identities to the bulk operation only after choosing a target with enough places", async () => {
    render(<TourAllocationPage />);
    fireEvent.click(screen.getByLabelText("Select Person a"));
    fireEvent.click(screen.getByLabelText("Select Person b"));
    expect(screen.getByRole("option", { name: /Hall · 0/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Assign seva" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "t" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "bulk",
        body: {
          target_id: "t",
          kind: "primary",
          notes: "",
          submission_ids: ["sa", "sb"],
        },
      }),
    );
  });
  it("allocates unlinked guest and interstate EOIs independently without inventing SIMS history", async () => {
    const data = board();
    data.candidates = [
      {
        ...data.candidates[0],
        identity_mode: "guest",
        display_name: "Guest A",
        sevadar_id: null,
        external_reference_id: "",
        attendance_12m: null,
      },
      {
        ...data.candidates[1],
        identity_mode: "verified",
        display_name: "B.K.",
        sevadar_id: null,
        external_reference_id: "34",
        attendance_12m: null,
      },
    ];
    mock.board.mockReturnValue({ data });
    render(<TourAllocationPage />);
    expect(screen.getAllByText(/No local SIMS match/)).toHaveLength(2);
    expect(screen.queryByText(/Attendance \(last 12 months\): 0/)).toBeNull();
    expect(screen.queryByText("Seva history")).toBeNull();
    expect(screen.getByText("Guest EOI")).toBeVisible();
    expect(screen.getByText("Verified EOI · 34")).toBeVisible();
    fireEvent.click(screen.getByLabelText("Select Guest A"));
    expect(screen.getByLabelText("Select B.K.")).not.toBeChecked();
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "t" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "create",
        body: {
          target_id: "t",
          kind: "primary",
          notes: "",
          submission_id: "sa",
        },
      }),
    );
    await waitFor(() =>
      expect(screen.getByLabelText("Select Guest A")).not.toBeChecked(),
    );
    fireEvent.click(screen.getByLabelText("Select Guest A"));
    fireEvent.click(screen.getByLabelText("Select B.K."));
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "t" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenLastCalledWith({
        action: "bulk",
        body: {
          target_id: "t",
          kind: "primary",
          notes: "",
          submission_ids: ["sa", "sb"],
        },
      }),
    );
    expect(mock.confirm).not.toHaveBeenCalled();
  });
  it("an unlinked primary placement belongs to only that EOI", () => {
    const data = board();
    data.candidates = data.candidates.map((c) => ({
      ...c,
      sevadar_id: null,
      attendance_12m: null,
    }));
    data.assignments = [
      {
        id: "p",
        submission_id: "sa",
        display_name: "Person a",
        sevadar_id: null,
        source_centre_name: "Darwin",
        target_id: "t",
        target_label: "Parking",
        eligible: true,
        notes: "",
        kind: "primary",
        version: 1,
      },
    ];
    mock.board.mockReturnValue({ data });
    render(<TourAllocationPage />);
    fireEvent.click(screen.getByLabelText("Without a primary placement"));
    expect(screen.queryByLabelText("Select Person a")).toBeNull();
    expect(screen.getByLabelText("Select Person b")).toBeVisible();
    fireEvent.click(screen.getByLabelText("Select Person b"));
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "t" },
    });
    expect(screen.getByRole("button", { name: "Assign seva" })).toBeEnabled();
  });
  it("saves an edit using the originally reviewed revision, not the latest list revision", async () => {
    const data = board();
    data.assignments = [
      {
        id: "assignment",
        display_name: "Person a",
        submission_id: "sa",
        sevadar_id: "a",
        source_centre_name: "Darwin",
        target_id: "t",
        target_label: "Parking",
        eligible: true,
        notes: "before",
        kind: "primary",
        version: 3,
      },
    ];
    mock.board.mockReturnValue({ data });
    const view = render(<TourAllocationPage />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    mock.board.mockReturnValue({
      data: { ...data, assignments: [{ ...data.assignments[0], version: 4 }] },
    });
    view.rerender(<TourAllocationPage />);
    fireEvent.change(screen.getByLabelText("Allocation notes (optional)"), {
      target: { value: "Updated" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "update",
        id: "assignment",
        body: { target_id: "t", kind: "primary", notes: "Updated", version: 3 },
      }),
    );
  });
  it("shows archived placements without offering edits or removal", () => {
    const data = board();
    data.events[0].archived = true;
    data.assignments = [
      {
        id: "assignment",
        display_name: "Person a",
        submission_id: "sa",
        sevadar_id: "a",
        source_centre_name: "Darwin",
        target_id: "t",
        target_label: "Parking",
        eligible: false,
        notes: "",
        kind: "primary",
        version: 1,
      },
    ];
    mock.board.mockReturnValue({ data });
    render(<TourAllocationPage />);
    expect(
      screen.getByText("Archived event: placements are read-only."),
    ).toBeVisible();
    expect(screen.getByText("Person a")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
  });
  it("requires an explicit search, selection and confirmation to link a guest", async () => {
    const guest = {
      id: "g",
      guest_name: "Test guest",
      source_location: "canberra",
      source_centre_name: "Canberra",
      display_name: null,
      sevadar_id: null,
      revision: "old",
    };
    mock.guests.mockReturnValue({ data: { items: [guest], total: 1 } });
    mock.people.mockImplementation(
      (_h: string, _id: string, search: string) => ({
        data: search
          ? [
              {
                sevadar_id: "local",
                display_name: "Test Person",
                source_centre_name: "Canberra",
                legacy_sevadar_id: 101,
              },
            ]
          : [],
      }),
    );
    render(<TourAllocationPage />);
    fireEvent.click(screen.getByRole("button", { name: "Find match" }));
    fireEvent.change(screen.getByLabelText("Search active sevadars"), {
      target: { value: "101" },
    });
    expect(screen.queryByText("Test Person")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Search SIMS" }));
    fireEvent.click(screen.getByRole("button", { name: "Select match" }));
    expect(mock.confirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm match" }));
    await waitFor(() =>
      expect(mock.confirm).toHaveBeenCalledWith({ guest, sevadarId: "local" }),
    );
  });
  it("requires confirmation to undo a reviewed guest match", async () => {
    const guest = {
      id: "g",
      guest_name: "Test guest",
      source_location: "brisbane",
      source_centre_name: "Brisbane",
      display_name: "Person",
      sevadar_id: "s",
      revision: "original",
    };
    mock.guests.mockImplementation((_host: string, status: string) => ({
      data: {
        items: status === "matched" ? [guest] : [],
        total: status === "matched" ? 1 : 0,
      },
    }));
    render(<TourAllocationPage />);
    fireEvent.change(screen.getByLabelText("Guest list"), {
      target: { value: "matched" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Undo match" }));
    expect(mock.confirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Undo guest match" }));
    await waitFor(() =>
      expect(mock.confirm).toHaveBeenCalledWith({ guest, sevadarId: null }),
    );
  });
});
