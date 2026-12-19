import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TourAllocationPage from "./page";
import { TourEventWorkspace } from "./flow";
const boardView = (host: "melbourne" | "sydney" | "perth" = "melbourne") => (
  <TourEventWorkspace host={host} eventId="e" />
);
import type { TourAllocationWorkspace } from "@/lib/api-types";
import type { AllocationAttendanceWindow } from "@/lib/tour-allocation-api";

// Full roster workflows can exceed the default 5s under parallel V8 coverage.
const workflowBudget = { timeout: 20_000 };

async function chooseParking() {
  const user = userEvent.setup();
  const picker = screen.getByRole("combobox", { name: "Seva area" });
  if (picker.getAttribute("aria-expanded") !== "true") await user.click(picker);
  await user.click(await screen.findByRole("option", { name: /^Parking/i }));
}

const mock = vi.hoisted(() => ({
  me: vi.fn(),
  hosts: vi.fn(),
  board: vi.fn(),
  started: vi.fn(),
  setup: vi.fn(),
  push: vi.fn(),
  change: vi.fn(),
  guests: vi.fn(),
  guest: vi.fn(),
  people: vi.fn(),
  confirm: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mock.push }) }));
vi.mock("@/lib/hooks/use-current-user", () => ({ useCurrentUser: mock.me }));
vi.mock("@/lib/tour-allocation-api", () => ({
  useTourHosts: mock.hosts,
  useStartedTourAllocations: mock.started,
  useTourAllocation: mock.board,
  useTourAllocationSetup: mock.setup,
  useChangeTourAllocation: () => ({ mutateAsync: mock.change }),
}));
vi.mock("@/lib/tour-allocation-guests-api", () => ({
  guestPageSize: 20,
  useAllocationGuests: mock.guests,
  useAllocationGuest: mock.guest,
  useGuestMatchOptions: mock.people,
  useMatchAllocationGuest: () => ({ mutateAsync: mock.confirm }),
}));
const user = {
  is_national: true,
  roles: ["NATIONAL_ADMIN"],
  national_permissions: ["tour_eoi.read", "tour_eoi.allocate", "tour.manage"],
};
function board(host = "melbourne"): TourAllocationWorkspace {
  return {
    can_publish_event_seva: false,
    events: [{ id: "e", name: "Test master tour", archived: false }],
    can_review_availability: false,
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
function boardWithApplicants(count: number): TourAllocationWorkspace {
  const data = board();
  const sample = data.candidates[0];
  data.candidates = Array.from({ length: count }, (_, i) => ({
    ...sample,
    submission_id: `eoi-${i + 1}`,
    sevadar_id: null,
    display_name: `Applicant ${i + 1}`,
    external_reference_id: `ref-${i + 1}`,
    source_centre_id: "darwin",
    source_centre_name: "Darwin",
  }));
  data.targets[0].required_count = count;
  return data;
}
beforeEach(() => {
  vi.resetAllMocks();
  mock.me.mockReturnValue({ user, can: () => true });
  mock.hosts.mockReturnValue({ data: ["melbourne", "sydney", "perth"] });
  mock.started.mockReturnValue({ data: [] });
  mock.setup.mockImplementation((host: string) => ({
    data: host ? { events: board(host).events } : undefined,
  }));
  mock.board.mockImplementation((h: string) => ({ data: board(h) }));
  mock.guests.mockReturnValue({ data: { items: [], total: 0 } });
  mock.people.mockReturnValue({ data: [] });
});
afterEach(cleanup);
function openGuestMatching() {
  render(<TourAllocationPage />);
  fireEvent.change(screen.getByLabelText("Host tour"), {
    target: { value: "sydney" },
  });
  const open = screen.getByRole("button", {
    name: "Match guest records (optional)",
  });
  expect(open).toHaveAttribute("aria-expanded", "false");
  expect(mock.guests).not.toHaveBeenCalled();
  fireEvent.click(open);
  expect(mock.guests).toHaveBeenCalledWith("sydney", "unmatched", 0);
}
describe("Tour EOI allocation", () => {
  it("applies inclusive custom attendance dates without losing other roster filters", () => {
    let pending = true;
    mock.board.mockImplementation(
      (_host, _event, _access, window: AllocationAttendanceWindow) => {
        const data = board();
        if (window.period === "custom" && !pending)
          data.candidates[0].attendance_12m = 1;
        return {
          data,
          isPlaceholderData: window.period === "custom" && pending,
        };
      },
    );
    const view = render(boardView());
    fireEvent.click(screen.getByRole("button", { name: "More filters" }));
    const period = screen.getByRole("combobox", { name: "Attendance period" });
    expect(period).toHaveValue("12m");
    const attendanceComparison = (label: string) =>
      screen.getByLabelText(label, { selector: "select" });
    fireEvent.change(attendanceComparison("Attendance (last 12 months)"), {
      target: { value: "gte" },
    });
    fireEvent.change(screen.getByLabelText("Attendance count"), {
      target: { value: "2" },
    });
    fireEvent.click(screen.getByLabelText("Select Person a"));
    fireEvent.change(period, { target: { value: "custom" } });
    const apply = screen.getByRole("button", { name: "Apply dates" });
    fireEvent.change(screen.getByLabelText("Attendance from"), {
      target: { value: "2026-11-20" },
    });
    expect(apply).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Attendance to"), {
      target: { value: "2026-11-10" },
    });
    expect(apply).toBeDisabled();
    expect(screen.getByText(/End date must be/)).toBeVisible();
    expect(mock.board.mock.lastCall?.[3]).toEqual({ period: "12m" });
    fireEvent.change(screen.getByLabelText("Attendance to"), {
      target: { value: "2026-11-20" },
    });
    fireEvent.click(apply);
    expect(mock.board.mock.lastCall?.[3]).toEqual({
      period: "custom",
      from: "2026-11-20",
      to: "2026-11-20",
    });
    expect(screen.getByText(/Updating attendance/)).toBeVisible();
    expect(
      screen.queryByRole("table", { name: "Eligible EOI roster" }),
    ).toBeNull();
    pending = false;
    view.rerender(boardView());
    const label = "Attendance (20 Nov 2026 – 20 Nov 2026)";
    expect(screen.getByRole("columnheader", { name: label })).toBeVisible();
    expect(attendanceComparison(label)).toHaveValue("gte");
    expect(screen.getByLabelText("Attendance count")).toHaveValue(2);
    expect(screen.queryByLabelText("Select Person a")).toBeNull();
    expect(screen.getByLabelText("Select Person b")).toBeVisible();
    expect(
      screen.queryByRole("group", { name: "Roster selection" }),
    ).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(period).toHaveValue("12m");
    expect(screen.getByLabelText("Select Person a")).toBeVisible();
    expect(screen.queryByLabelText("Attendance from")).toBeNull();
  }, 20_000);
  it("can change the attendance period without applying a count comparison", () => {
    render(boardView());
    fireEvent.click(screen.getByRole("button", { name: "More filters" }));
    const period = screen.getByLabelText("Attendance period");
    for (const [value, title] of [
      ["6m", "last 6 months"],
      ["1m", "last month"],
    ]) {
      fireEvent.change(period, { target: { value } });
      expect(mock.board.mock.lastCall?.[3]).toEqual({ period: value });
      expect(
        screen.getByRole("columnheader", { name: `Attendance (${title})` }),
      ).toBeVisible();
    }
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(period).toHaveValue("12m");
  });
  it("scopes Tour Coordinators to their assigned host and hides contact management", () => {
    mock.me.mockReturnValue({
      user: {
        is_national: false,
        roles: ["TOUR_COORDINATOR"],
        permissions_by_centre: { p: ["tour_eoi.read", "tour_eoi.allocate"] },
        national_permissions: [],
      },
      can: () => false,
    });
    mock.hosts.mockReturnValue({ data: ["perth"] });
    const view = render(<TourAllocationPage />);
    expect(screen.getByLabelText("Host tour")).toHaveValue("perth");
    expect(screen.queryByRole("option", { name: "Melbourne" })).toBeNull();
    expect(screen.queryByText(/Match guest records/)).toBeNull();
    expect(screen.queryByText(/Import applicant contacts/)).toBeNull();
    view.rerender(boardView("melbourne"));
    expect(
      screen.getByRole("heading", { name: "No allocation access" }),
    ).toBeVisible();
    expect(mock.board).not.toHaveBeenCalled();
    const perth = board("perth");
    perth.candidates[0] = {
      ...perth.candidates[0],
      identity_mode: "guest",
      sevadar_id: null,
    };
    mock.board.mockReturnValue({ data: perth });
    view.rerender(boardView("perth"));
    expect(screen.getByText("WA a")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Find match/ })).toBeNull();
    expect(mock.guest).not.toHaveBeenCalled();
    expect(screen.queryByText(/Import applicant contacts/)).toBeNull();
    expect(screen.queryByRole("link", { name: /plan demand/i })).toBeNull();
  });
  it.each([
    { ...user, is_national: false },
    { ...user, national_permissions: ["tour_eoi.read", "tour.manage"] },
    { ...user, national_permissions: ["tour_eoi.read", "tour_eoi.allocate"] },
    { ...user, national_permissions: ["tour_eoi.allocate", "tour.manage"] },
  ])(
    "does not fetch a national roster without every planning permission",
    (u) => {
      mock.me.mockReturnValue({ user: u, can: () => true });
      render(
        <>
          <TourAllocationPage />
          {boardView()}
        </>,
      );
      expect(screen.getAllByText("No allocation access")).toHaveLength(2);
      expect(mock.started).not.toHaveBeenCalled();
      expect(mock.setup).not.toHaveBeenCalled();
      expect(mock.board).not.toHaveBeenCalled();
      expect(mock.guests).not.toHaveBeenCalled();
    },
  );
  it("lists started work in server order with direct event links, including demand without placements", () => {
    mock.started.mockReturnValue({
      data: [
        {
          host: "sydney",
          event_id: "sydney-27",
          event_name: "April tour",
          placement_count: 0,
          area_count: 1,
        },
        {
          host: "melbourne",
          event_id: "mel-27",
          event_name: "April tour",
          placement_count: 1,
          area_count: 2,
        },
      ],
    });
    render(<TourAllocationPage />);
    const list = screen.getByRole("region", {
      name: "Allocations in progress",
    });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(
      within(rows[0]).getByText("1 seva area · 0 allocations"),
    ).toBeVisible();
    expect(
      within(rows[0]).getByRole("link", {
        name: "Continue allocation for April tour (Sydney)",
      }),
    ).toHaveAttribute("href", "/tour-eoi/allocation/sydney/sydney-27");
    expect(
      within(rows[1]).getByText("2 seva areas · 1 allocation"),
    ).toBeVisible();
    expect(
      within(rows[1]).getByRole("link", {
        name: "Continue allocation for April tour (Melbourne)",
      }),
    ).toHaveAttribute("href", "/tour-eoi/allocation/melbourne/mel-27");
    expect(screen.queryByLabelText("Host tour")).not.toBeInTheDocument();
    expect(mock.setup).not.toHaveBeenCalled();
    expect(mock.board).not.toHaveBeenCalled();
    expect(mock.guests).not.toHaveBeenCalled();
    const another = screen.getByRole("button", {
      name: "Start another allocation",
    });
    expect(another).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(another);
    expect(another).toHaveAttribute("aria-expanded", "true");
    fireEvent.change(screen.getByLabelText("Host tour"), {
      target: { value: "perth" },
    });
    expect(
      screen.getByRole("button", { name: "Match guest records (optional)" }),
    ).toBeVisible();
    expect(mock.guests).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Master Tour event"), {
      target: { value: "e" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(mock.push).toHaveBeenCalledWith("/tour-eoi/allocation/perth/e");
  });
  it("distinguishes loading and failure from an empty list, with retry and independent manual setup", () => {
    const retry = vi.fn();
    mock.started.mockReturnValue({ isLoading: true });
    const page = render(<TourAllocationPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading allocations");
    expect(screen.queryByText(/No allocations in progress/)).toBeNull();
    expect(mock.setup).not.toHaveBeenCalled();
    mock.started.mockReturnValue({ isError: true, refetch: retry });
    page.rerender(<TourAllocationPage />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not load allocations",
    );
    expect(screen.queryByText(/No allocations in progress/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
    fireEvent.click(
      screen.getByRole("button", { name: "Choose a tour manually" }),
    );
    expect(screen.getByLabelText("Host tour")).toBeVisible();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });
  it("opens only the requested host and event after Next, without fetching people on setup", () => {
    render(<TourAllocationPage />);
    expect(screen.getByText(/No allocations in progress/)).toBeVisible();
    const host = screen.getByLabelText("Host tour");
    const event = screen.getByLabelText("Master Tour event");
    const next = screen.getByRole("button", { name: "Next" });
    expect(host).toHaveValue("");
    expect(event).toBeDisabled();
    expect(next).toBeDisabled();
    fireEvent.change(host, { target: { value: "melbourne" } });
    expect(next).toBeDisabled();
    fireEvent.change(event, { target: { value: "e" } });
    expect(next).toBeEnabled();
    fireEvent.change(host, { target: { value: "perth" } });
    expect(event).toHaveValue("");
    expect(next).toBeDisabled();
    fireEvent.change(event, { target: { value: "e" } });
    fireEvent.click(next);
    expect(mock.push).toHaveBeenCalledWith("/tour-eoi/allocation/perth/e");
    expect(mock.board).not.toHaveBeenCalled();
    expect(mock.guests).not.toHaveBeenCalled();
  });
  it("does not offer Next for a host without events", () => {
    mock.setup.mockReturnValue({ data: { events: [] } });
    render(<TourAllocationPage />);
    fireEvent.change(screen.getByLabelText("Host tour"), {
      target: { value: "sydney" },
    });
    expect(
      screen.getByText(/No Master Tour events are set up for Sydney/),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });
  it("closes guest matching when switching hosts and does not load the new guest list", () => {
    openGuestMatching();
    mock.guests.mockClear();
    fireEvent.change(screen.getByLabelText("Host tour"), {
      target: { value: "perth" },
    });
    expect(
      screen.getByRole("button", { name: "Match guest records (optional)" }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Guest list")).toBeNull();
    expect(mock.guests).not.toHaveBeenCalled();
  });
  it("does not render applicants for a mismatched event link", () => {
    render(<TourEventWorkspace host="perth" eventId="other" />);
    expect(screen.getByText("Allocation unavailable")).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Back to allocations" }),
    ).toHaveAttribute("href", "/tour-eoi/allocation");
    expect(mock.guests).not.toHaveBeenCalled();
  });
  it("omits the planned places and feed details panels from both event views", () => {
    render(boardView());
    for (const name of [/^Roster$/, /^Allocations/]) {
      const tab = screen.getByRole("tab", { name });
      fireEvent.click(tab);
      expect(tab).toHaveAttribute("aria-selected", "true");
      expect(screen.queryByText(/^Planned places/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/^EOI feed details/i)).not.toBeInTheDocument();
    }
  });
  it("offers demand setup in the roster only when the event has no planned places", () => {
    mock.board.mockReturnValue({ data: { ...board(), targets: [] } });
    render(boardView());
    const setupLink = { name: /demand planning/i };
    expect(
      within(screen.getByRole("tabpanel", { name: "Roster" })).getByRole(
        "link",
        setupLink,
      ),
    ).toHaveAttribute("href", "/allocation");
    fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    expect(screen.queryByRole("link", setupLink)).not.toBeInTheDocument();
  });
  it("shows source, availability and history; changing hosts clears the selection", () => {
    const view = render(boardView());
    expect(
      screen.queryByRole("heading", { name: "Guest EOI reconciliation" }),
    ).toBeNull();
    expect(mock.guests).not.toHaveBeenCalled();
    const row = screen.getByText("Person a").closest("tr")!;
    expect(within(row).getByText("Darwin")).toBeVisible();
    expect(within(row).getByText("Unavailable: Sunday")).toBeVisible();
    expect(within(row).getByRole("cell", { name: /12 days$/ })).toBeVisible();
    fireEvent.click(screen.getByLabelText("Select Person a"));
    expect(screen.getByText("1 selected")).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Seva area" })).toBeNull();
    view.rerender(boardView("perth"));
    expect(screen.getByText("WA a")).toBeVisible();
    expect(screen.queryByText("Person a")).toBeNull();
    expect(
      screen.queryByRole("group", { name: "Roster selection" }),
    ).toBeNull();
    expect(mock.change).not.toHaveBeenCalled();
  }, 20_000);
  it("sends selected identities to the bulk operation only after choosing a target with enough places", async () => {
    render(boardView());
    fireEvent.click(screen.getByLabelText("Select Person a"));
    fireEvent.click(screen.getByLabelText("Select Person b"));
    fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
    const editor = within(
      await screen.findByRole("dialog", { name: "Assign selected applicants" }),
    );
    const save = editor.getByRole("button", { name: "Assign seva" });
    expect(save).toBeDisabled();
    const user = userEvent.setup();
    const area = editor.getByRole("combobox", { name: "Seva area" });
    await user.click(area);
    const choices = within(
      await screen.findByRole("listbox", { name: "Seva areas" }),
    );
    expect(
      choices.getByRole("option", { name: /^Hall.*full/i }),
    ).toHaveAttribute("aria-disabled", "true");
    const parking = choices.getByRole("option", {
      name: /^Parking.*4 places left/i,
    });
    await user.click(parking);
    expect(area).toHaveAttribute("aria-expanded", "false");
    const role = editor.getByRole("combobox", { name: "Seva role" });
    expect(role).toHaveValue("SEVADAR");
    expect(
      within(role)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual([
      "Sevadar",
      "Head Incharge",
      "Second Incharge",
      "Third IC",
      "Secondary Sevadar",
    ]);
    await user.selectOptions(role, "SECONDARY");
    expect(mock.change).not.toHaveBeenCalled();
    fireEvent.click(save);
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "bulk",
        body: {
          target_id: "t",
          role: "SECONDARY",
          notes: "",
          submission_ids: ["sa", "sb"],
        },
      }),
    );
  }, 20_000);
  it.each(["single", "bulk"] as const)(
    "offers all seva roles in Sydney for a %s allocation including regional guests",
    workflowBudget,
    async (mode) => {
      const data = board("sydney");
      data.configured_sources = ["sydney", "sydney-regional"];
      data.candidates[0] = {
        ...data.candidates[0],
        identity_mode: "guest",
        sevadar_id: null,
        source_location_slug: "sydney-regional",
        source_centre_name: "Sydney Regional",
      };
      mock.board.mockReturnValue({ data });
      render(boardView("sydney"));
      if (mode === "bulk") {
        fireEvent.click(screen.getByLabelText("Select Person a"));
        fireEvent.click(screen.getByLabelText("Select Person b"));
        fireEvent.click(
          screen.getByRole("button", { name: "Assign selected" }),
        );
      } else {
        const row = screen.getByLabelText("Select Person a").closest("tr")!;
        fireEvent.click(
          within(row).getByRole("button", { name: "Assign seva to Person a" }),
        );
      }
      await chooseParking();
      const role = screen.getByRole("combobox", { name: "Seva role" });
      const offered = Array.from(
        (role as HTMLSelectElement).options,
        (o) => o.value,
      );
      expect(offered.sort()).toEqual([
        "ASSISTANT_SECRETARY",
        "CHAIRMAN",
        "CONVENOR",
        "HEAD_SEVADAR",
        "NATIONAL_TREASURER",
        "RELIEF_SEVADAR",
        "REPRESENTATIVE",
        "SECONDARY",
        "SECONDARY_AFTER",
        "SECONDARY_BEFORE",
        "SECOND_INCHARGE",
        "SECRETARY",
        "SEVADAR",
        "THIRD_INCHARGE",
        "TREASURER",
      ]);
      expect(role).toHaveValue("SEVADAR");
      await userEvent.selectOptions(role, "SECONDARY_AFTER");
      fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
      await waitFor(() =>
        expect(mock.change).toHaveBeenCalledWith({
          action: mode === "bulk" ? "bulk" : "create",
          body: {
            role: "SECONDARY_AFTER",
            target_id: "t",
            notes: "",
            ...(mode === "bulk"
              ? { submission_ids: ["sa", "sb"] }
              : { submission_id: "sa" }),
          },
        }),
      );
    },
  );
  it("retains the standard three roles in the Perth roster", () => {
    render(boardView("perth"));
    const row = screen.getByLabelText("Select WA a").closest("tr")!;
    const role = within(row).getByRole("combobox", {
      name: "Role for new allocation for WA a",
    });
    expect(
      Array.from((role as HTMLSelectElement).options, (o) => o.text),
    ).toEqual(["Sevadar", "Head Incharge", "Second Incharge"]);
  });
  it.each([
    ["sydney", "RELIEF_SEVADAR", "Relief Sevadar"],
    ["melbourne", "SECONDARY", "Secondary Sevadar"],
  ] as const)(
    "can view and change a host-specific role on a saved %s allocation",
    workflowBudget,
    async (host, savedRole, label) => {
      const data = board(host);
      data.assignments = [
        {
          id: "allocation",
          display_name: "Person a",
          submission_id: "sa",
          sevadar_id: "a",
          source_centre_name: "Canberra",
          target_id: "t",
          target_label: "Parking",
          eligible: true,
          notes: "",
          role: savedRole,
          version: 2,
        },
      ];
      mock.board.mockReturnValue({ data });
      render(boardView(host));
      expect(
        within(
          screen.getByRole("group", { name: "Saved allocation: Parking" }),
        ).getByText(label),
      ).toBeVisible();
      fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
      expect(screen.getByText(`Role: ${label}`)).toBeVisible();
      fireEvent.click(screen.getByRole("button", { name: "Edit" }));
      const role = screen.getByRole("combobox", { name: "Seva role" });
      expect(role).toHaveValue(savedRole);
      expect(
        within(role).getByRole("option", {
          name: host === "melbourne" ? "Third IC" : "Third Incharge",
        }),
      ).toHaveValue("THIRD_INCHARGE");
      await userEvent.selectOptions(role, "THIRD_INCHARGE");
      fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
      await waitFor(() =>
        expect(mock.change).toHaveBeenCalledWith({
          action: "update",
          id: "allocation",
          body: {
            role: "THIRD_INCHARGE",
            target_id: "t",
            notes: "",
            version: 2,
          },
        }),
      );
    },
  );
  it("selects all matching EOIs within the limit and leaves other source centres unselected", () => {
    const data = boardWithApplicants(4);
    data.candidates[0].source_centre_id = "adelaide";
    data.candidates[0].source_centre_name = "Adelaide";
    mock.board.mockReturnValue({ data });
    render(boardView());
    fireEvent.change(screen.getByLabelText("Source centre"), {
      target: { value: "darwin" },
    });
    const header = screen.getByRole("checkbox", {
      name: "Select this page",
    });
    fireEvent.click(screen.getByLabelText("Select Applicant 2"));
    expect(header).toBePartiallyChecked();
    fireEvent.click(
      screen.getByRole("button", { name: "Select all 3 matching" }),
    );
    expect(header).toBeChecked();
    expect(screen.getByText("3 selected")).toBeVisible();
    expect(screen.getByLabelText("Select Applicant 4")).toBeChecked();
    fireEvent.change(screen.getByLabelText("Source centre"), {
      target: { value: "" },
    });
    expect(header).toBePartiallyChecked();
    expect(screen.getByLabelText("Select Applicant 1")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(header).not.toBeChecked();
    expect(header).not.toBePartiallyChecked();
    expect(screen.getByLabelText("Select Applicant 4")).not.toBeChecked();
    expect(screen.getByLabelText("Select Applicant 2")).not.toBeChecked();
    expect(mock.change).not.toHaveBeenCalled();
  }, 20_000);
  it("preserves the selection across filters and warns when assigning hidden people", () => {
    mock.board.mockReturnValue({ data: boardWithApplicants(101) });
    render(boardView());
    const header = screen.getByRole("checkbox", {
      name: "Select this page",
    });
    fireEvent.click(header);
    fireEvent.change(screen.getByLabelText("Search people"), {
      target: { value: "Applicant 101" },
    });
    expect(header).not.toBeChecked();
    expect(header).not.toBePartiallyChecked();
    expect(screen.getByLabelText("Select Applicant 101")).not.toBeChecked();
    expect(
      screen.getByText(
        "100 selected · 100 hidden by current filters · 100-person limit reached",
      ),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
    expect(
      screen.getByRole("heading", { name: "Assign seva to 100 selected" }),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.change(screen.getByLabelText("Search people"), {
      target: { value: "" },
    });
    expect(screen.getByLabelText("Select Applicant 1")).toBeChecked();
    expect(mock.change).not.toHaveBeenCalled();
  }, 30_000);
  it("caps cross-page selection at 100 and can assign just the current page", async () => {
    mock.board.mockReturnValue({ data: boardWithApplicants(103) });
    render(boardView());
    const header = screen.getByRole("checkbox", {
      name: "Select this page",
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Add next 100 matching" }),
    );
    expect(header).toBeChecked();
    expect(screen.getByLabelText("Select Applicant 100")).toBeChecked();
    expect(screen.queryByLabelText("Select Applicant 101")).toBeNull();
    expect(
      screen.getByText("100 selected · 100-person limit reached"),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Assign seva" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(header).toBeDisabled();
    expect(screen.getByLabelText("Select Applicant 101")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    fireEvent.click(header);
    expect(header).toBeChecked();
    expect(screen.getByText("3 selected")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
    await chooseParking();
    expect(mock.change).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "bulk",
        body: {
          target_id: "t",
          role: "SEVADAR",
          notes: "",
          submission_ids: ["eoi-101", "eoi-102", "eoi-103"],
        },
      }),
    );
    expect(mock.change).toHaveBeenCalledTimes(1);
  }, 30_000);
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
    render(boardView());
    const attendance = screen.getByRole("columnheader", {
      name: "Attendance (last 12 months)",
    }) as HTMLTableCellElement;
    for (const name of ["Guest A", "B.K."]) {
      const row = screen.getByLabelText(`Select ${name}`).closest("tr")!;
      expect(within(row).getByText(/No local SIMS match/)).toBeVisible();
      expect(row.cells[attendance.cellIndex]).toHaveTextContent(/Unavailable$/);
    }
    expect(screen.queryByRole("cell", { name: /\b0 days$/ })).toBeNull();
    expect(screen.queryByText("Seva history")).toBeNull();
    expect(screen.getByText("Guest EOI")).toBeVisible();
    expect(screen.queryByText(/Verified EOI/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Select Guest A"));
    expect(screen.getByLabelText("Select B.K.")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
    await chooseParking();
    fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "create",
        body: {
          target_id: "t",
          role: "SEVADAR",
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
    fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
    await chooseParking();
    fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenLastCalledWith({
        action: "bulk",
        body: {
          target_id: "t",
          role: "SEVADAR",
          notes: "",
          submission_ids: ["sa", "sb"],
        },
      }),
    );
    expect(mock.confirm).not.toHaveBeenCalled();
  });
  it("an unlinked placement belongs to only that EOI", async () => {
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
        role: "SEVADAR",
        version: 1,
      },
    ];
    mock.board.mockReturnValue({ data });
    render(boardView());
    fireEvent.click(screen.getByRole("button", { name: "Unassigned" }));
    expect(screen.queryByLabelText("Select Person a")).toBeNull();
    expect(screen.getByLabelText("Select Person b")).toBeVisible();
    fireEvent.click(screen.getByLabelText("Select Person b"));
    fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
    await chooseParking();
    expect(screen.getByRole("button", { name: "Assign seva" })).toBeEnabled();
  });
  it("renders saved assignment thumbnails without roster candidates and falls back to initials", () => {
    const data = board();
    data.candidates = [];
    const thumbnail = "/api/v1/files/synthetic-person?variant=thumbnail";
    const matched = {
      id: "saved-match",
      submission_id: "eoi-match",
      display_name: "Matched Applicant",
      sevadar_id: "local-match",
      photo_url: thumbnail,
      source_centre_name: "Darwin",
      target_id: "t",
      target_label: "Parking",
      eligible: true,
      notes: "",
      role: "SEVADAR" as const,
      version: 1,
    };
    data.assignments = [
      matched,
      {
        ...matched,
        id: "saved-stale",
        display_name: "Former Applicant",
        eligible: false,
      },
      {
        ...matched,
        id: "saved-guest",
        submission_id: "eoi-guest",
        display_name: "Unlinked Guest",
        sevadar_id: null,
      },
      {
        ...matched,
        id: "saved-missing",
        submission_id: "eoi-missing",
        display_name: "Missing Photo",
        sevadar_id: "local-missing",
        photo_url: null,
      },
      {
        ...matched,
        id: "saved-unsafe",
        submission_id: "eoi-unsafe",
        display_name: "Unsafe Photo",
        sevadar_id: "local-unsafe",
        photo_url: "/api/v1/files/synthetic-person?variant=original",
      },
    ];
    mock.board.mockReturnValue({ data });
    render(boardView());
    fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    const table = within(
      screen.getByRole("table", { name: "Saved allocations" }),
    );
    const matchedRow = within(
      table.getByRole("row", { name: /Matched Applicant/ }),
    );
    const image = matchedRow.getByRole("img", { name: "Matched Applicant" });
    expect((image as HTMLImageElement).src).toBe(
      new URL(thumbnail, window.location.href).href,
    );
    fireEvent.error(image);
    expect(matchedRow.queryByRole("img")).toBeNull();
    expect(matchedRow.getByText("MA")).toBeVisible();
    for (const [name, initials] of [
      [/Unlinked Guest/, "UG"],
      [/Former Applicant/, "FA"],
      [/Missing Photo/, "MP"],
      [/Unsafe Photo/, "UP"],
    ] as const) {
      const row = within(table.getByRole("row", { name }));
      expect(row.queryByRole("img")).toBeNull();
      expect(row.getByText(initials)).toBeVisible();
    }
  });
  it("uses a roster-only thumbnail only for the same saved identity and never overrides a withheld photo", () => {
    const data = board();
    const [candidate] = data.candidates;
    candidate.photo_url = "/api/v1/files/roster-person?variant=thumbnail";
    const saved = {
      id: "old-api",
      submission_id: candidate.submission_id,
      sevadar_id: candidate.sevadar_id,
      display_name: candidate.display_name,
      source_centre_name: candidate.source_centre_name,
      target_id: "t",
      target_label: "Parking",
      eligible: true,
      notes: "",
      role: "SEVADAR" as const,
      version: 1,
    };
    data.assignments = [
      saved,
      { ...saved, id: "changed", sevadar_id: "someone-else" },
      { ...saved, id: "withheld", photo_url: null },
    ];
    mock.board.mockReturnValue({ data });
    render(boardView());
    fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    const rows = within(
      screen.getByRole("table", { name: "Saved allocations" }),
    ).getAllByRole("row");
    const image = within(rows[1]).getByRole("img") as HTMLImageElement;
    expect(image.src).toBe(
      new URL(candidate.photo_url, window.location.href).href,
    );
    expect(within(rows[2]).queryByRole("img")).toBeNull();
    expect(within(rows[3]).queryByRole("img")).toBeNull();
  });
  it("keeps edits on a revision conflict and reloads the latest revision only by request", async () => {
    const data = board();
    // The existing placement already consumes the last place in Parking.
    data.targets[0].assigned_count = data.targets[0].required_count;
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
        role: "HEAD_SEVADAR",
        version: 3,
      },
    ];
    mock.board.mockReturnValue({ data });
    const view = render(boardView());
    expect(
      within(
        screen.getByRole("group", { name: "Saved allocation: Parking" }),
      ).getByText("Head Incharge"),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    expect(
      within(
        screen.getByRole("table", { name: "Saved allocations" }),
      ).getByText("Role: Head Incharge"),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const currentArea = screen.getByRole("combobox", { name: "Seva area" });
    expect(currentArea).toHaveValue("Parking");
    expect(currentArea).toBeEnabled();
    const role = screen.getByRole("combobox", { name: "Seva role" });
    expect(role).toHaveValue("HEAD_SEVADAR");
    fireEvent.change(role, { target: { value: "SECOND_INCHARGE" } });
    expect(screen.getByLabelText("Allocation notes (optional)")).toHaveValue(
      "before",
    );
    mock.board.mockReturnValue({
      data: {
        ...data,
        assignments: [
          {
            ...data.assignments[0],
            notes: "Another planner's notes",
            version: 4,
          },
        ],
      },
    });
    view.rerender(boardView());
    fireEvent.change(screen.getByLabelText("Allocation notes (optional)"), {
      target: { value: "Updated" },
    });
    mock.change.mockRejectedValueOnce({ response: { status: 409 } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "update",
        id: "assignment",
        body: {
          target_id: "t",
          notes: "Updated",
          role: "SECOND_INCHARGE",
          version: 3,
        },
      }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /saved allocation has changed/i,
    );
    expect(screen.getByLabelText("Allocation notes (optional)")).toHaveValue(
      "Updated",
    );
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: /discard my edits and load latest/i }),
    );
    expect(screen.getByLabelText("Allocation notes (optional)")).toHaveValue(
      "Another planner's notes",
    );
    expect(
      screen.getByRole("heading", { name: "Edit allocation for Person a" }),
    ).toHaveFocus();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(mock.change).toHaveBeenCalledTimes(1);
  });
  it("edits under the triggering row, preserves input for retry, and restores focus on save or cancel", async () => {
    const data = board();
    data.assignments = data.candidates.map((c) => ({
      id: c.submission_id,
      submission_id: c.submission_id,
      sevadar_id: c.sevadar_id,
      display_name: c.display_name,
      source_centre_name: c.source_centre_name,
      target_id: "t",
      target_label: "Parking",
      eligible: true,
      notes: "before",
      role: "SEVADAR",
      version: 1,
    }));
    mock.board.mockReturnValue({ data });
    render(boardView());
    fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    const table = screen.getByRole("table", { name: "Saved allocations" });
    const row = within(table).getByText("Person b").closest("tr")!;
    const edit = within(row).getByRole("button", { name: "Edit" });
    fireEvent.click(edit);
    const heading = screen.getByRole("heading", {
      name: "Edit allocation for Person b",
    });
    expect(heading).toHaveFocus();
    expect(heading.closest("tr")?.previousElementSibling).toBe(row);
    fireEvent.change(screen.getByLabelText("Allocation notes (optional)"), {
      target: { value: "Keep this draft" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Seva role" }), {
      target: { value: "HEAD_SEVADAR" },
    });
    mock.change.mockRejectedValueOnce({ response: { status: 503 } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Allocation not saved",
    );
    expect(screen.getByLabelText("Allocation notes (optional)")).toHaveValue(
      "Keep this draft",
    );
    expect(screen.getByRole("combobox", { name: "Seva role" })).toHaveValue(
      "HEAD_SEVADAR",
    );
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(edit).toHaveFocus());
    expect(mock.change).toHaveBeenCalledTimes(2);
    expect(mock.change.mock.calls[1]).toEqual(mock.change.mock.calls[0]);
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(edit);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(edit).toHaveFocus());
    expect(mock.change).toHaveBeenCalledTimes(2);
  });
  it("removes only the confirmed placement from an applicant row, keeping the EOI and its other placement", async () => {
    const data = board();
    const parking = {
      id: "plan-parking",
      submission_id: "sa",
      sevadar_id: "a",
      display_name: "Person a",
      source_centre_name: "Darwin",
      target_id: "t",
      target_label: "Parking",
      eligible: true,
      notes: "",
      role: "SEVADAR" as const,
      version: 2,
    };
    const hall = {
      ...parking,
      id: "plan-hall",
      target_id: "t2",
      target_label: "Hall",
      version: 7,
    };
    data.assignments = [parking, hall];
    data.targets[0].assigned_count = 1;
    mock.board.mockReturnValue({ data });
    const view = render(boardView());
    const personRow = () =>
      within(
        screen.getByRole("table", { name: "Eligible EOI roster" }),
      ).getByRole("row", { name: /Select Person a/ });
    const removeParking = () =>
      within(personRow()).getByRole("button", {
        name: "Remove Parking from Person a",
      });
    const removeHall = () =>
      within(personRow()).getByRole("button", {
        name: "Remove Hall from Person a",
      });
    const user = userEvent.setup();
    await user.click(removeParking());
    let dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Parking");
    expect(dialog).toHaveTextContent("Person a");
    expect(mock.change).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(mock.change).not.toHaveBeenCalled();
    expect(removeParking()).toBeVisible();
    await user.click(removeHall());
    dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Hall");
    expect(dialog).toHaveTextContent("Person a");
    expect(dialog).toHaveTextContent(/EOI/);
    expect(mock.change).not.toHaveBeenCalled();
    await user.click(
      within(dialog).getByRole("button", { name: "Remove allocation" }),
    );
    await waitFor(() =>
      expect(mock.change).toHaveBeenCalledWith({
        action: "delete",
        id: "plan-hall",
        version: 7,
      }),
    );
    expect(mock.change).toHaveBeenCalledTimes(1);
    // Supply the workspace that a successful query invalidation/refetch returns.
    mock.board.mockReturnValue({
      data: {
        ...data,
        targets: [data.targets[0], { ...data.targets[1], assigned_count: 0 }],
        assignments: [parking],
      },
    });
    view.rerender(boardView());
    expect(removeParking()).toBeVisible();
    expect(
      within(personRow()).queryByRole("button", {
        name: "Remove Hall from Person a",
      }),
    ).toBeNull();
    expect(screen.getByLabelText("Select Person b")).toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    expect(screen.getAllByRole("button", { name: "Remove" })).toHaveLength(1);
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
        role: "SEVADAR",
        version: 1,
      },
    ];
    mock.board.mockReturnValue({ data });
    render(boardView());
    expect(
      screen.getByText("Archived event: allocations are read-only."),
    ).toBeVisible();
    expect(screen.getByText("Person a")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove\b/ })).toBeNull();
  });
  it("reviews only the chosen unmatched roster guest and confirms without leaving or allocating", async () => {
    const data = board();
    data.guest_feed_enabled = true;
    const guest = {
      id: "sa",
      guest_name: "Roster Guest",
      source_location: "darwin",
      source_centre_name: "Darwin",
      display_name: null,
      sevadar_id: null,
      revision: "current-revision",
    };
    data.candidates[0] = {
      ...data.candidates[0],
      identity_mode: "guest",
      sevadar_id: null,
      display_name: guest.guest_name,
    };
    data.candidates[1] = { ...data.candidates[1], sevadar_id: null }; // Verified but unlinked.
    data.candidates.push({
      ...data.candidates[0],
      submission_id: "other-guest",
      sevadar_id: "already-linked",
    });
    mock.board.mockReturnValue({ data });
    mock.guest.mockReturnValue({ data: guest });
    mock.people.mockImplementation(
      (_host: string, _id: string, search: string) => ({
        data:
          search === "101"
            ? [
                {
                  sevadar_id: "local",
                  display_name: "Local Person",
                  source_centre_name: "Melbourne",
                  legacy_sevadar_id: 101,
                },
              ]
            : [],
      }),
    );
    const view = render(boardView());
    expect(mock.guest).not.toHaveBeenCalled();
    expect(screen.getAllByRole("button", { name: /^Find match/ })).toHaveLength(
      1,
    );
    fireEvent.change(screen.getByLabelText("Search people"), {
      target: { value: "Roster" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Find match for Roster Guest" }),
    );
    expect(mock.guest).toHaveBeenCalledWith("melbourne", guest.id);
    expect(mock.guests).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Find SIMS match" });
    const search = within(dialog).getByLabelText("Search active sevadars");
    expect(search).toHaveValue(guest.guest_name);
    expect(
      within(dialog).getByText(
        "Searching active SIMS records in Darwin and the Melbourne tour host.",
      ),
    ).toBeVisible();
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Search SIMS" }),
    );
    expect(within(dialog).getByRole("status")).toHaveTextContent(
      "No active SIMS records match “Roster Guest” in Darwin and the Melbourne tour host.",
    );
    fireEvent.change(search, { target: { value: "101" } });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Search SIMS" }),
    );
    expect(mock.people).toHaveBeenLastCalledWith("melbourne", guest.id, "101");
    const choose = within(dialog).getByRole("button", { name: "Select match" });
    fireEvent.click(choose);
    const review = () =>
      screen.getByRole("dialog", { name: "Confirm the guest’s identity" });
    expect(review()).toHaveTextContent("Local Person (Melbourne, ID 101)");
    fireEvent.click(within(review()).getByRole("button", { name: "Cancel" }));
    expect(mock.confirm).not.toHaveBeenCalled();
    fireEvent.click(choose);
    const updatedGuest = { ...guest, revision: "updated-revision" };
    mock.guest.mockReturnValue({ data: updatedGuest });
    view.rerender(boardView());
    expect(within(dialog).getByRole("alert")).toHaveTextContent(/EOI changed/);
    expect(screen.queryByRole("button", { name: "Confirm match" })).toBeNull();
    expect(mock.confirm).not.toHaveBeenCalled();
    fireEvent.click(choose);
    fireEvent.click(
      within(review()).getByRole("button", { name: "Confirm match" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(mock.confirm).toHaveBeenCalledWith({
      guest: updatedGuest,
      sevadarId: "local",
    });
    expect(mock.change).not.toHaveBeenCalled();
    expect(mock.push).not.toHaveBeenCalled();
    mock.board.mockReturnValue({
      data: {
        ...data,
        candidates: data.candidates.map((c) =>
          c.submission_id === guest.id ? { ...c, sevadar_id: "local" } : c,
        ),
      },
    });
    view.rerender(boardView());
    expect(screen.queryByRole("button", { name: /^Find match/ })).toBeNull();
    expect(screen.getByLabelText("Search people")).toHaveValue("Roster");
  });
  it("opens a linked guest's profile only with read access at their SIMS home centre", () => {
    const data = board();
    data.candidates[0] = {
      ...data.candidates[0],
      identity_mode: "guest",
      source_centre_id: "darwin",
      profile_centre_id: "melbourne",
    };
    mock.board.mockReturnValue({ data });
    const allow = (centre: string) =>
      mock.me.mockReturnValue({
        user,
        can: () => true,
        canInCentre: (permission: string, id: string) =>
          permission === "sevadar.read" && id === centre,
      });
    allow("darwin");
    const view = render(boardView());
    expect(screen.queryByRole("link", { name: "Person a" })).toBeNull();
    allow("melbourne");
    view.rerender(boardView());
    expect(screen.getByRole("link", { name: "Person a" })).toHaveAttribute(
      "href",
      expect.stringContaining("/sevadars/a?"),
    );
  });
  it.each(["other", null])(
    "cannot overwrite a linked roster guest (visible SIMS ID: %s)",
    (sevadarId) => {
      const data = board();
      data.guest_feed_enabled = true;
      data.candidates[0] = {
        ...data.candidates[0],
        identity_mode: "guest",
        sevadar_id: null,
      };
      mock.board.mockReturnValue({ data });
      mock.guest.mockReturnValue({
        data: {
          id: "sa",
          guest_name: "Person a",
          source_location: "darwin",
          source_centre_name: "Darwin",
          is_linked: true,
          sevadar_id: sevadarId,
          display_name: sevadarId ? "Already Matched" : null,
          revision: "new",
        },
      });
      render(boardView());
      fireEvent.click(
        screen.getByRole("button", { name: "Find match for Person a" }),
      );
      const dialog = screen.getByRole("dialog", { name: "Find SIMS match" });
      expect(within(dialog).getByText(/already linked/i)).toBeVisible();
      expect(
        within(dialog).queryByLabelText("Search active sevadars"),
      ).toBeNull();
      expect(mock.confirm).not.toHaveBeenCalled();
    },
  );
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
    openGuestMatching();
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
    openGuestMatching();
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
