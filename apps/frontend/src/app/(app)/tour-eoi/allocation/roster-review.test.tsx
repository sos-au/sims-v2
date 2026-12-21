import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import type { TourHost } from "@/lib/tour-allocation";
import type { AllocationAttendanceWindow } from "@/lib/tour-allocation-api";
import { MaterialProvider } from "@/components/providers/material-provider";
import { AllocationRoster } from "./roster";

// Each test renders the whole roster workspace. Under parallel V8 coverage on
// CI runners, tests with the 5 s default failed on runner speed alone.
vi.setConfig({ testTimeout: 20_000 });

const mutate = vi.hoisted(() => vi.fn());
vi.mock("@/lib/tour-allocation-api", () => ({
  useChangeTourAllocation: () => ({ mutateAsync: mutate, isPending: false }),
}));
const sample = {
  sevadar_id: "s-1",
  identity_mode: "verified" as const,
  submission_id: "e-1",
  source_centre_name: "Melbourne",
  source_centre_id: "mel",
  external_reference_id: "12345",
  display_name: "Test Volunteer",
  availability: "partial",
  unavailable_dates: ["Saturday"],
  attendance_12m: 8,
  existing_seva: [{ category: "Satsang", area: "Kitchen", role: "SEVADAR" }],
  last_tour_seva: {
    category: "Master Tour",
    area: "Legacy area",
    sub_area: "Portables",
    event: "Winter Tour",
    year: 2024,
    role: "SEVADAR",
  },
  tour_seva_history: [{ area: "Hall", year: 2026 }],
  photo_url: "/api/v1/files/synthetic-thumbnail?variant=thumbnail",
};
function setup(
  prepare?: (data: TourAllocationWorkspace) => void,
  host: TourHost = "melbourne",
  attendanceWindow: AllocationAttendanceWindow = { period: "12m" },
) {
  const data: TourAllocationWorkspace = {
    can_publish_event_seva: false,
    event_id: "event",
    can_review_availability: true,
    events: [{ id: "event", name: "Master Tour 2027", archived: false }],
    configured_sources: ["melbourne", "adelaide"],
    guest_feed_enabled: true,
    candidates: [
      sample,
      {
        ...sample,
        display_name: "Test Guest",
        submission_id: "e-2",
        sevadar_id: null,
        identity_mode: "guest",
        external_reference_id: null,
        source_centre_name: "Adelaide",
        source_centre_id: "adl",
        availability: "yes",
        unavailable_dates: [],
        attendance_12m: null,
        existing_seva: [],
        last_tour_seva: null,
        tour_seva_history: null,
        photo_url: null,
      },
    ],
    targets: [
      { id: "t-1", label: "Hall", required_count: 3, assigned_count: 1 },
      { id: "t-2", label: "Bus", required_count: 2, assigned_count: 0 },
    ],
    assignments: [
      {
        id: "a-1",
        submission_id: "e-1",
        sevadar_id: "s-1",
        display_name: "Test Volunteer",
        source_centre_name: "Melbourne",
        target_id: "t-1",
        target_label: "Hall",
        role: "SEVADAR",

        notes: "",
        version: 1,
        eligible: true,
      },
    ],
  };
  prepare?.(data);
  render(
    <AllocationRoster
      data={data}
      attendanceWindow={attendanceWindow}
      changeAttendanceWindow={vi.fn()}
      host={host}
      canPlanDemand={false}
      accessKey="test"
    />,
    { wrapper: MaterialProvider },
  );
}
beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);
// These workflows render, filter and re-render the full roster several times.
// Their jsdom interactions can exceed Vitest's default under parallel coverage.
const workflowBudget = { timeout: 20_000 };
// The area menu mounts in a portal, outside the editor and its roster row.
async function sevaAreaOptions() {
  const menu = await screen.findByRole(
    "listbox",
    { name: "Seva areas" },
    { timeout: 5_000 },
  );
  return within(menu);
}
const attendanceLabel = "Attendance (last 12 months)";
const tourHistoryLabel = "Last Tour Seva";
function openMoreFilters() {
  const more = screen.queryByText(/^More filters/, { selector: "button" });
  if (more) fireEvent.click(more);
}
const changeFilter = (label: string, value: string) => {
  if (
    [attendanceLabel, "Age (approx.)", "Gender", tourHistoryLabel].includes(
      label,
    )
  )
    openMoreFilters();
  fireEvent.change(
    screen.getByLabelText(label, { selector: "select, input" }),
    { target: { value } },
  );
};
function chooseFilterOption(select: HTMLElement, name: string | RegExp) {
  const { value } = within(select).getByRole<HTMLOptionElement>("option", {
    name,
  });
  fireEvent.change(select, { target: { value } });
}
async function chooseCurrentSeva(
  user: ReturnType<typeof userEvent.setup>,
  name: string,
) {
  await user.click(
    screen.getByLabelText("Current seva", { selector: "input" }),
  );
  const choices = within(await screen.findByRole("listbox"));
  await user.click(choices.getByRole("option", { name }));
}
const currentSubArea = { name: "Current seva sub-area" };
function expectNoCurrentSubArea() {
  expect(screen.queryByLabelText(currentSubArea.name)).toBeNull();
}
it("keeps frequent filters visible and identifies hidden criteria without clearing them", () => {
  setup();
  const status = within(
    screen.getByRole("group", { name: "Allocation status" }),
  );
  expect(
    status.getByRole("button", { name: "All applicants" }),
  ).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(status.getByRole("button", { name: "Unassigned" }));
  expect(shownApplicants()).toEqual(["Guest"]);
  expect(status.getByRole("button", { name: "Unassigned" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  fireEvent.click(status.getByRole("button", { name: "All applicants" }));
  expect(screen.queryByRole("combobox", { name: attendanceLabel })).toBeNull();
  changeFilter(attendanceLabel, "eq");
  changeFilter("Attendance count", "8");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  fireEvent.click(screen.getByRole("button", { name: "Fewer filters (1)" }));
  const remove = screen.getByRole("button", {
    name: "Remove filter: Attendance: Exactly 8 days",
  });
  expect(remove).toBeVisible();
  expect(
    screen.getByRole("button", { name: "More filters (1)" }),
  ).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(remove);
  expect(shownApplicants()).toEqual(["Guest", "Volunteer"]);
  expect(
    screen.queryByRole("group", { name: "Additional filters" }),
  ).toBeNull();
});
it("counts people once in the status shortcuts and keeps the search when switching", () => {
  setup((data) => {
    data.assignments.push({
      ...data.assignments[0],
      id: "second-placement",
      target_id: "other-area",
    });
  });
  const status = within(
    screen.getByRole("group", { name: "Allocation status" }),
  );
  const all = status.getByRole("button", { name: "All applicants" });
  const unassigned = status.getByRole("button", { name: "Unassigned" });
  const assigned = status.getByRole("button", { name: "Assigned" });
  expect(all).toHaveTextContent("2");
  expect(assigned).toHaveTextContent("1");
  expect(unassigned).toHaveTextContent("1");
  changeFilter("Search people", "guest");
  expect(all).toHaveTextContent("1");
  expect(assigned).toHaveTextContent("0");
  fireEvent.click(assigned);
  expect(shownApplicants()).toEqual([]);
  fireEvent.click(unassigned);
  expect(shownApplicants()).toEqual(["Guest"]);
  expect(screen.getByRole("searchbox", { name: "Search people" })).toHaveValue(
    "guest",
  );
});
it("filters roster applicants by their saved event sub-area, including placements under an earlier EOI", () => {
  setup((data) => {
    data.candidates[0] = {
      ...data.candidates[0],
      submission_id: "returning-eoi",
    };
    data.candidates.push({
      ...sample,
      display_name: "Test Unassigned",
      submission_id: "unassigned-eoi",
      sevadar_id: "unassigned-person",
      existing_seva: [{ category: "Satsang", area: "Hall", role: "SEVADAR" }],
    });
    const original = data.assignments[0];
    data.assignments.push(
      { ...original, id: "also-bus", target_id: "t-2", target_label: "Bus" },
      {
        ...original,
        id: "guest-on-bus",
        submission_id: "e-2",
        sevadar_id: null,
        display_name: "Test Guest",
        source_centre_name: "Adelaide",
        target_id: "t-2",
        target_label: "Bus",
      },
    );
    data.targets[1].assigned_count = 2;
  });
  openMoreFilters();
  const area = screen.getByRole("combobox", { name: "Allocated sub-area" });
  expect(area).toBeVisible();
  expect(area).toHaveValue("");
  chooseFilterOption(area, "Hall");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  chooseFilterOption(area, "Bus");
  expect(shownApplicants()).toEqual(["Guest", "Volunteer"]);
  changeFilter("Source centre", "adelaide");
  expect(shownApplicants()).toEqual(["Guest"]);
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(area).toHaveValue("");
  expect(shownApplicants()).toEqual(["Guest", "Unassigned", "Volunteer"]);
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  const savedArea = screen.getByRole("combobox", { name: "Sub-area" });
  expect(savedArea).toHaveDisplayValue("All sub-areas");
  chooseFilterOption(savedArea, "Bus");
  const saved = within(
    screen.getByRole("table", { name: "Saved allocations" }),
  );
  expect(saved.getAllByRole("row", { name: /Test Volunteer/ })).toHaveLength(1);
  expect(saved.getByRole("row", { name: /Test Guest/ })).toBeVisible();
  expect(saved.queryByText("Hall")).toBeNull();
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("compares multi-year roster counts above the EOI list API's 1,000-day limit", () => {
  setup(
    (data) => {
      data.candidates[0] = { ...sample, attendance_12m: 1_350 };
      data.candidates.push({
        ...sample,
        submission_id: "other",
        sevadar_id: "other",
        display_name: "Test Other",
        attendance_12m: 1_000,
      });
    },
    "melbourne",
    { period: "custom", from: "2021-01-01", to: "2025-12-31" },
  );
  openMoreFilters();
  const attendance = screen.getByRole("combobox", { name: /^Attendance \(/ });
  fireEvent.change(attendance, { target: { value: "gt" } });
  changeFilter("Attendance count", "1000");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  fireEvent.change(attendance, { target: { value: "between" } });
  changeFilter("Attendance count", "1200");
  changeFilter("Attendance upper count", "1400");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  fireEvent.click(screen.getByRole("button", { name: "Fewer filters (2)" }));
  expect(
    screen.getByRole("button", {
      name: "Remove filter: Attendance (01 Jan 2021 – 31 Dec 2025)",
    }),
  ).toBeVisible();
  expect(
    screen.getByRole("button", {
      name: "Remove filter: Attendance: 1200–1400 days",
    }),
  ).toBeVisible();
}, 20_000);
it.each([
  [
    "melbourne",
    ["melbourne", "adelaide", "tasmania", "darwin"],
    ["Adelaide", "Darwin", "Melbourne", "Tasmania"],
  ],
  [
    "sydney",
    ["sydney-regional", "sydney", "brisbane", "canberra", "central-coast"],
    ["Brisbane", "Canberra", "Central Coast", "Sydney", "Sydney Regional"],
  ],
  ["perth", ["perth"], ["Perth"]],
] as const)(
  "shows all and only configured sources with zero eligible EOIs for %s",
  (host, sources, labels) => {
    setup((data) => {
      data.candidates = [];
      data.assignments = [];
      data.configured_sources = [...sources];
    }, host);
    const filter = screen.getByLabelText("Source centre");
    expect(
      within(filter)
        .getAllByRole("option")
        .slice(1)
        .map((o) => o.textContent),
    ).toEqual(labels.map((label) => `${label} (0 eligible)`));
    expect(
      screen.getByText(/No eligible EOIs are in the synced roster/),
    ).toBeVisible();
    expect(screen.queryByText(/EOI feed details/i)).not.toBeInTheDocument();
    changeFilter("Source centre", sources[0]);
    expect(
      screen.getByText(/No eligible EOIs from .* are in the synced roster/),
    ).toBeVisible();
    expect(screen.queryByText(/EOI feed details/i)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("checkbox", { name: "Select this page" }),
    ).toBeNull();
    expect(mutate).not.toHaveBeenCalled();
  },
);

it("uses the EOI source instead of the storage centre, keeps real history discoverable and does not count placements as extra applicants", () => {
  setup((data) => {
    data.configured_sources = ["melbourne", "adelaide", "darwin", "tasmania"];
    // Both rows are stored at the host. Only one is actually a Melbourne EOI.
    data.candidates[0] = {
      ...data.candidates[0],
      source_location_slug: "melbourne",
    };
    data.candidates[1] = {
      ...data.candidates[1],
      source_centre_name: "Melbourne",
      source_centre_id: "mel",
      source_location_slug: "adelaide",
    };
    const original = data.assignments[0];
    data.assignments.push(
      {
        ...original,
        id: "p2",
        submission_id: "e-2",
        display_name: "Test Guest",
        target_label: "Bus",
        source_location_slug: "adelaide",
      },
      {
        ...original,
        id: "p3",
        submission_id: "previous",
        display_name: "Prior applicant",
        source_centre_name: "Legacy Centre",
        source_location_slug: null,
      },
    );
  });
  const menu = within(screen.getByLabelText("Source centre"));
  expect(menu.getAllByRole("option").map((o) => o.textContent)).toEqual([
    "All contributing centres",
    "Adelaide (1 eligible)",
    "Darwin (0 eligible)",
    "Legacy Centre (0 eligible)",
    "Melbourne (1 eligible)",
    "Tasmania (0 eligible)",
  ]);
  changeFilter("Source centre", "adelaide");
  expect(shownApplicants()).toEqual(["Guest"]);
  const guest = applicantRow("Test Guest");
  expect(within(guest).getByText("Adelaide")).toBeVisible();
  expect(
    screen.getByRole("tab", { name: /^Allocations\s*\(3\)$/ }),
  ).toBeVisible();
  changeFilter("Availability", "partial");
  expect(
    screen.getByText(/No eligible EOIs from Adelaide match these filters/),
  ).toBeVisible();
  expect(
    menu.getByRole("option", { name: "Adelaide (1 eligible)" }),
  ).toBeInTheDocument();
  changeFilter("Source centre", "legacy-centre");
  expect(
    screen.getByText(
      /No eligible EOIs from Legacy Centre are in the synced roster/,
    ),
  ).toBeVisible();
  expect(screen.queryByText("Prior applicant")).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  changeFilter("Source centre", "legacy-centre");
  expect(screen.getByRole("row", { name: /Prior applicant/ })).toBeVisible();
  expect(screen.queryByRole("row", { name: /Test Guest/ })).toBeNull();
  expect(
    screen.getByRole("heading", { name: "Allocations (1)" }),
  ).toBeVisible();
  expect(
    screen.getByRole("tab", { name: /^Allocations\s*\(3\)$/ }),
  ).toHaveAttribute("aria-selected", "true");
}, 20_000);
it("shows saved placement counts instead of unknown eligibility for archived events", () => {
  setup((data) => {
    data.events[0].archived = true;
    data.candidates = [];
    data.availability_dates = ["2027-04-16"];
    data.assignments[0].source_location_slug = "adelaide";
  });
  expect(screen.queryByRole("combobox", { name: "Gender" })).toBeNull();
  expect(screen.queryByRole("combobox", { name: "Availability" })).toBeNull();
  expect(screen.queryByLabelText("Available on")).toBeNull();
  const menu = within(screen.getByLabelText("Source centre"));
  expect(
    menu.getByRole("option", { name: "Adelaide (1 allocation)" }),
  ).toBeInTheDocument();
  expect(
    menu.getByRole("option", { name: "Melbourne (0 allocations)" }),
  ).toBeInTheDocument();
  changeFilter("Source centre", "adelaide");
  expect(screen.getByRole("row", { name: /Test Volunteer/ })).toBeVisible();
  expect(
    screen.queryByRole("table", { name: "Eligible EOI roster" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
  expect(
    screen.queryByRole("region", { name: "Availability workbooks" }),
  ).toBeNull();
});
function attendanceRoster() {
  setup((data) => {
    for (const [name, count] of [
      ["Zero", 0],
      ["One", 1],
      ["Unknown", null],
      ["Interstate", 8],
    ] as const) {
      const interstate = name === "Interstate" || name === "Unknown";
      data.candidates.push({
        ...sample,
        display_name: "Test " + name,
        sevadar_id: "sim-" + name,
        submission_id: "eoi-" + name,
        attendance_12m: count,
        source_centre_name: interstate ? "Adelaide" : "Melbourne",
        source_centre_id: interstate ? "adl" : "mel",
      });
    }
  });
}
it("counts open places per area without subtracting surplus placements in another area", () => {
  setup((data) => {
    data.targets = [
      { id: "t-1", label: "Hall", required_count: 4, assigned_count: 1 },
      { id: "t-2", label: "Bus", required_count: 1, assigned_count: 2 },
      { id: "t-3", label: "Tea", required_count: 1, assigned_count: 1 },
    ];
    const original = data.assignments[0];
    data.assignments.push(
      { ...original, id: "p2", target_id: "t-2", target_label: "Bus" },
      {
        ...original,
        id: "p3",
        submission_id: "e-2",
        sevadar_id: null,
        display_name: "Test Guest",
        target_id: "t-2",
        target_label: "Bus",
      },
      { ...original, id: "p4", target_id: "t-3", target_label: "Tea" },
    );
  });
  fireEvent.click(screen.getByRole("tab", { name: "Area board" }));
  const coverage = within(
    screen.getByRole("region", { name: "Event area coverage" }),
  );
  expect(coverage.getByText("Places to fill")).toBeVisible();
  expect(coverage.getByRole("definition")).toHaveTextContent(/^3$/);
  for (const [lane, area] of [
    ["Needs people", "Hall"],
    ["Demand met", "Tea"],
    ["Over demand", "Bus"],
  ]) {
    const section = screen.getByRole("region", { name: lane });
    expect(
      within(section).getByRole("button", { name: "View team for " + area }),
    ).toBeVisible();
    const assignPeople = within(section).getByRole("button", {
      name: "Assign people to " + area,
    });
    expect(assignPeople).toBeEnabled();
  }
  expect(mutate).not.toHaveBeenCalled();
});
it("adds to the chosen area without resetting the roster selection or offering an existing team member's newer EOI", async () => {
  setup((data) => {
    data.candidates[0] = { ...data.candidates[0], submission_id: "newer-eoi" };
    data.targets[0].required_count = data.targets[0].assigned_count;
  });
  const user = userEvent.setup();
  await user.click(
    screen.getByRole("checkbox", { name: "Select Test Volunteer" }),
  );
  await user.click(screen.getByRole("tab", { name: "Area board" }));
  await user.click(
    screen.getByRole("button", { name: "Assign people to Hall" }),
  );
  const picker = within(
    screen.getByRole("dialog", { name: "Assign people to Hall" }),
  );
  expect(picker.queryByRole("checkbox", { name: /Test Volunteer/ })).toBeNull();
  await user.click(picker.getByRole("checkbox", { name: /Test Guest/ }));
  expect(picker.getByRole("status")).toHaveTextContent("Over demand by 1");
  expect(mutate).not.toHaveBeenCalled();
  await user.click(picker.getByRole("button", { name: "Assign 1 person" }));
  expect(mutate).toHaveBeenCalledExactlyOnceWith({
    action: "create",
    body: {
      target_id: "t-1",
      submission_id: "e-2",
      role: "SEVADAR",
      notes: "",
    },
  });
  expect(screen.getByRole("tab", { name: "Area board" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await user.click(screen.getByRole("tab", { name: "Roster" }));
  expect(
    screen.getByRole("checkbox", { name: "Select Test Volunteer" }),
  ).toBeChecked();
});
it("confirms before replacing a selection, then finds candidates for the chosen area without saving", async () => {
  setup();
  const user = userEvent.setup();
  fireEvent.click(screen.getByLabelText("Select Test Volunteer"));
  changeFilter("Search people", "no such applicant");
  const openBoard = () =>
    fireEvent.click(screen.getByRole("tab", { name: "Area board" }));
  const findPeople = (area: string) => {
    fireEvent.click(
      screen.getByRole("button", { name: "Assign people to " + area }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Use roster filters" }));
  };
  const replacement = () =>
    screen.getByRole("dialog", { name: "Start a new area selection?" });
  const confirmReplacement = () =>
    user.click(
      within(replacement()).getByRole("button", {
        name: "Start new selection",
      }),
    );
  openBoard();
  expect(
    screen.queryByRole("button", { name: "View team for Bus" }),
  ).toBeNull();
  findPeople("Bus");
  await user.click(
    within(replacement()).getByRole("button", { name: "Cancel" }),
  );
  fireEvent.click(screen.getByRole("tab", { name: "Roster" }));
  expect(screen.getByRole("searchbox", { name: "Search people" })).toHaveValue(
    "no such applicant",
  );
  expect(
    within(screen.getByRole("group", { name: "Roster selection" })).getByRole(
      "status",
    ),
  ).toHaveTextContent("1 selected · 1 hidden by current filters");
  openBoard();
  findPeople("Bus");
  await confirmReplacement();
  expect(screen.getByRole("tab", { name: "Roster" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.getByRole("searchbox", { name: "Search people" })).toHaveValue(
    "",
  );
  // Include the volunteer already assigned to a different area.
  expect(shownApplicants()).toEqual(["Guest", "Volunteer"]);
  expect(screen.getByLabelText("Select Test Volunteer")).not.toBeChecked();
  fireEvent.click(screen.getByRole("checkbox", { name: "Select this page" }));
  const selection = within(
    screen.getByRole("group", { name: "Roster selection" }),
  );
  const assign = selection.getByRole("button", { name: "Assign selected" });
  fireEvent.click(assign);
  const bulkDialog = within(
    screen.getByRole("dialog", { name: "Assign selected applicants" }),
  );
  expect(bulkDialog.getByRole("combobox", { name: "Seva area" })).toHaveValue(
    "Bus",
  );
  expect(bulkDialog.getByRole("button", { name: "Assign seva" })).toBeEnabled();
  expect(mutate).not.toHaveBeenCalled();
  await user.click(bulkDialog.getByRole("button", { name: "Cancel" }));
  expect(
    screen.queryByRole("dialog", { name: "Assign selected applicants" }),
  ).toBeNull();
  await waitFor(() => expect(assign).toHaveFocus());
  openBoard();
  findPeople("Hall");
  await confirmReplacement();
  expect(shownApplicants()).toEqual(["Guest"]);
  expect(
    screen.getByRole("checkbox", { name: "Select Test Guest" }),
  ).not.toBeChecked();
  fireEvent.click(
    screen.getByRole("button", { name: "Assign seva to Test Guest" }),
  );
  expect(screen.getByRole("combobox", { name: "Seva area" })).toHaveValue(
    "Hall",
  );
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  fireEvent.click(screen.getByRole("button", { name: "Clear area" }));
  expect(shownApplicants()).toEqual(["Guest", "Volunteer"]);
  fireEvent.click(
    screen.getByRole("button", { name: "Assign seva to Test Guest" }),
  );
  expect(screen.getByRole("combobox", { name: "Seva area" })).toHaveValue("");
  await user.keyboard("{Escape}");
  openBoard();
  findPeople("Bus");
  expect(
    screen.queryByRole("dialog", { name: "Start a new area selection?" }),
  ).toBeNull();
  expect(screen.getByRole("button", { name: "Clear area" })).toBeVisible();
  const heading = screen.getByRole("heading", {
    name: "Finding people for Bus",
  });
  await waitFor(() => expect(heading).toHaveFocus());
  expect(mutate).not.toHaveBeenCalled();
}, 30_000);
it("says how far an area is over demand while finding people for it", () => {
  setup((data) => {
    data.targets[0].assigned_count = 5;
  });
  fireEvent.click(screen.getByRole("tab", { name: "Area board" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Assign people to Hall" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Use roster filters" }));
  expect(
    within(screen.getByRole("region", { name: "Area selection" })).getByText(
      "2 over demand. People already allocated here are hidden.",
    ),
  ).toBeVisible();
});
it("opens one area’s saved team by ID and lets planners clear the filter without losing retired placements", () => {
  setup((data) => {
    const original = data.assignments[0];
    data.targets[1] = {
      id: "t-2",
      label: "Hall",
      required_count: 1,
      assigned_count: 1,
    };
    data.assignments.push(
      {
        ...original,
        id: "second-team",
        submission_id: "e-2",
        sevadar_id: null,
        display_name: "Test Guest",
        target_id: "t-2",
      },
      {
        ...original,
        id: "retired",
        display_name: "Retired placement",
        target_id: "retired-target",
      },
    );
  });
  // A team opened from the board is the whole team, even when a previous
  // search on the saved Allocations tab excluded everybody on it.
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  changeFilter("Search people", "No such applicant");
  expect(screen.queryByRole("table", { name: "Saved allocations" })).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "Area board" }));
  const demandMet = screen.getByRole("region", { name: "Demand met" });
  fireEvent.click(
    within(demandMet).getByRole("button", { name: "View team for Hall" }),
  );
  expect(screen.getByRole("tab", { name: /^Allocations/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  const areaSelect = screen.getByRole("combobox", { name: "Sub-area" });
  expect(areaSelect).toHaveValue("t-2");
  const saved = within(
    screen.getByRole("table", { name: "Saved allocations" }),
  );
  expect(saved.getByRole("row", { name: /Test Guest/ })).toBeVisible();
  expect(
    saved.queryByRole("row", { name: /Test Volunteer|Retired placement/ }),
  ).toBeNull();
  fireEvent.change(areaSelect, { target: { value: "t-1" } });
  expect(saved.getByRole("row", { name: /Test Volunteer/ })).toBeVisible();
  expect(
    saved.queryByRole("row", { name: /Test Guest|Retired placement/ }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(areaSelect).toHaveValue("");
  expect(
    within(areaSelect).getByRole("option", { name: "All sub-areas" }),
  ).toBeInTheDocument();
  expect(saved.getAllByRole("row")).toHaveLength(4);
  expect(saved.getByRole("row", { name: /Retired placement/ })).toBeVisible();
  expect(mutate).not.toHaveBeenCalled();
});
it("pages saved allocations in batches of 100 and returns to page one when filtered", () => {
  setup((data) => {
    const placement = data.assignments[0];
    data.assignments = Array.from({ length: 101 }, (_, i) => ({
      ...placement,
      id: `saved-${i}`,
      submission_id: `eoi-${i}`,
      sevadar_id: null,
      display_name: `Planner fixture ${i + 1}`,
    }));
  });
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  const list = within(screen.getByRole("table", { name: "Saved allocations" }));
  expect(list.getByText("Planner fixture 100")).toBeVisible();
  expect(list.queryByText("Planner fixture 101")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(list.queryByText("Planner fixture 100")).toBeNull();
  expect(list.getByText("Planner fixture 101")).toBeVisible();
  changeFilter("Search people", "Planner fixture 100");
  expect(list.getByText("Planner fixture 100")).toBeVisible();
  expect(list.queryByText("Planner fixture 101")).toBeNull();
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);

it("keeps the area planning board out of archived events", () => {
  setup((data) => {
    data.events[0].archived = true;
    data.candidates = [];
  });
  expect(
    screen.queryByRole("tab", { name: "Area board" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("table", { name: "Saved allocations" }),
  ).toBeVisible();
  expect(mutate).not.toHaveBeenCalled();
});
it("explains when an open event has no planned areas instead of claiming its staffing target is met", () => {
  setup((data) => {
    data.targets = [];
    data.assignments = [];
  });
  fireEvent.click(screen.getByRole("tab", { name: "Area board" }));
  const board = within(
    screen.getByRole("region", { name: "Event area coverage" }),
  );
  expect(board.getByText(/no planned areas/i)).toBeVisible();
  expect(board.queryByText("Places to fill")).not.toBeInTheDocument();
  expect(board.queryByRole("button", { name: /view team/i })).toBeNull();
  expect(mutate).not.toHaveBeenCalled();
});
function shownApplicants() {
  return screen
    .queryAllByLabelText(/^Select Test /, {
      selector: 'input[type="checkbox"]',
    })
    .map((box) => box.getAttribute("aria-label")!.slice("Select Test ".length))
    .sort();
}
function applicantRow(name: string) {
  return screen
    .getByLabelText("Select " + name, { selector: 'input[type="checkbox"]' })
    .closest("tr")!;
}
const ageLabel = "Age (approx.)";
it("filters roster applicants by recorded gender, combines filters and includes missing data only on request", () => {
  setup((data) => {
    data.candidates[0].gender = "F";
    for (const [name, gender] of [
      ["Other", "M"],
      ["Unreadable", null],
    ] as const) {
      data.candidates.push({
        ...sample,
        display_name: "Test " + name,
        submission_id: "e-" + name,
        sevadar_id: "s-" + name,
        gender,
      });
    }
  });
  expect(screen.queryByRole("combobox", { name: "Gender" })).toBeNull();
  openMoreFilters();
  const gender = screen.getByRole("combobox", { name: "Gender" });
  expect(
    within(gender).getByRole("option", { name: "All genders" }),
  ).toHaveProperty("selected", true);
  expect(gender).toHaveValue("");
  changeFilter("Gender", "M");
  expect(shownApplicants()).toEqual(["Other"]);
  changeFilter("Gender", "F");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  changeFilter("Source centre", "adelaide");
  expect(shownApplicants()).toEqual([]);
  changeFilter("Source centre", "");
  fireEvent.click(screen.getByRole("button", { name: "Fewer filters (1)" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Remove filter: Gender: Female" }),
  );
  expect(shownApplicants()).toEqual([
    "Guest",
    "Other",
    "Unreadable",
    "Volunteer",
  ]);
  changeFilter("Gender", "unknown");
  expect(shownApplicants()).toEqual(["Guest", "Unreadable"]);
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByLabelText("Gender")).toHaveValue("");
  expect(shownApplicants()).toEqual([
    "Guest",
    "Other",
    "Unreadable",
    "Volunteer",
  ]);
}, 20_000);
it("shows the allocated team's gender split for the event or selected area, independent of table filters", () => {
  setup((data) => {
    data.candidates[0].gender = "F";
    const saved = data.assignments[0];
    data.candidates.push({
      ...sample,
      submission_id: "e-3",
      sevadar_id: "s-3",
      gender: "M",
    });
    data.assignments.push(
      { ...saved, id: "also-bus", target_id: "t-2", target_label: "Bus" },
      {
        ...saved,
        id: "male-bus",
        submission_id: "e-3",
        sevadar_id: "s-3",
        target_id: "t-2",
        target_label: "Bus",
      },
    );
  });
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  const team = screen.getByRole("region", { name: "Allocated team" });
  // Three placements, but the woman allocated to both areas is counted once.
  expect(team).toHaveTextContent("50%");
  const eventSummary = team.textContent;
  changeFilter("Gender", "M");
  expect(team.textContent).toBe(eventSummary);
  changeFilter("Sub-area", "t-1");
  expect(team).toHaveTextContent("Hall");
  expect(team).toHaveTextContent("100%");
  expect(screen.getByText("No allocations match these filters.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(team.textContent).toBe(eventSummary);
});
it("filters saved placements using only a current eligible match to the same person and EOI", () => {
  setup((data) => {
    data.candidates[0].gender = "F";
    const saved = data.assignments[0];
    data.assignments.push(
      {
        ...saved,
        id: "changed",
        display_name: "Changed person",
        sevadar_id: "different",
      },
      {
        ...saved,
        id: "old",
        display_name: "Earlier EOI",
        submission_id: "old-eoi",
      },
      {
        ...saved,
        id: "revoked",
        display_name: "No longer eligible",
        eligible: false,
      },
    );
  });
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  const select = screen.getByRole("combobox", { name: "Gender" });
  const displayed = () =>
    within(screen.getByRole("table", { name: "Saved allocations" }))
      .getAllByRole("row")
      .slice(1)
      .map((row) => within(row).getAllByRole("cell")[0].textContent);
  expect(select).toHaveValue("");
  fireEvent.change(select, { target: { value: "F" } });
  expect(displayed()).toEqual([expect.stringContaining("Test Volunteer")]);
  fireEvent.change(select, { target: { value: "unknown" } });
  expect(displayed()).toHaveLength(3);
  for (const name of ["Changed person", "Earlier EOI", "No longer eligible"]) {
    expect(screen.getByRole("row", { name: new RegExp(name) })).toBeVisible();
  }
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(displayed()).toHaveLength(4);
});
it("filters saved allocations by their current EOI response, including guests, without using workbook reviews", () => {
  setup((data) => {
    const saved = data.assignments[0];
    data.candidates[0].gender = "F";
    saved.reviewed_tour_available = true;
    const guest = data.candidates[1];
    data.assignments.push(
      {
        ...saved,
        id: "guest",
        submission_id: guest.submission_id,
        sevadar_id: null,
        display_name: "Test Guest",
        source_centre_name: "Adelaide",
        reviewed_tour_available: false,
      },
      {
        ...saved,
        id: "old",
        submission_id: "old-eoi",
        display_name: "Earlier EOI",
      },
      {
        ...saved,
        id: "changed",
        sevadar_id: "s-2",
        display_name: "Changed identity",
      },
      { ...saved, id: "withdrawn", eligible: false, display_name: "Withdrawn" },
    );
  });
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  const availability = screen.getByRole("combobox", { name: "Availability" });
  expect(
    within(availability)
      .getAllByRole("option")
      .map((o) => o.textContent),
  ).toEqual(["All responses", "All dates", "Partial availability"]);
  expect(availability).toHaveValue("");
  const rows = () =>
    within(screen.getByRole("table", { name: "Saved allocations" }))
      .getAllByRole("row")
      .slice(1);
  expect(rows()).toHaveLength(5);
  changeFilter("Availability", "yes");
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toHaveTextContent("Test Guest");
  changeFilter("Availability", "partial");
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toHaveTextContent("Test Volunteer");
  changeFilter("Gender", "F");
  changeFilter("Source centre", "melbourne");
  expect(rows()[0]).toHaveTextContent("Test Volunteer");
  changeFilter("Availability", "yes");
  expect(
    screen.queryByRole("row", { name: /Test Guest|Test Volunteer/ }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(availability).toHaveValue("");
  expect(rows()).toHaveLength(5);
});
it.each(["Roster", "Allocations"])(
  "filters %s by confirmed availability on one specific date",
  workflowBudget,
  (tab) => {
    const friday = "2027-04-16";
    const saturday = "2027-04-17";
    const sunday = "2027-04-18";
    setup((data) => {
      data.availability_dates = [friday, saturday, sunday];
      const [volunteer, guest] = data.candidates;
      data.candidates = [
        {
          ...volunteer,
          available_dates: [friday],
          unavailable_dates: [saturday],
        },
        { ...guest, available_dates: [saturday] },
        {
          ...guest,
          display_name: "Test Unknown",
          submission_id: "no-dates",
          available_dates: [],
        },
      ];
      const saved = data.assignments[0];
      for (const candidate of data.candidates.slice(1)) {
        data.assignments.push({
          ...saved,
          id: candidate.submission_id,
          submission_id: candidate.submission_id,
          display_name: candidate.display_name,
          sevadar_id: null,
          source_centre_name: "Adelaide",
        });
      }
      data.assignments.push({
        ...saved,
        id: "stale",
        sevadar_id: "someone-else",
        display_name: "Test Stale",
      });
    });
    if (tab === "Allocations") {
      fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
    }
    const select = screen.getByRole("combobox", { name: "Available on" });
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => o.getAttribute("value")),
    ).toEqual(["", friday, saturday, sunday]);
    const rows = () =>
      screen.queryAllByRole("row", {
        name: /Test (Volunteer|Guest|Unknown|Stale)/,
      });
    changeFilter("Available on", friday);
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toHaveTextContent("Test Volunteer");
    changeFilter("Available on", sunday);
    expect(rows()).toHaveLength(0);
    changeFilter("Available on", saturday);
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toHaveTextContent("Test Guest");
    changeFilter("Availability", "partial");
    expect(rows()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(select).toHaveValue("");
    expect(rows()).toHaveLength(tab === "Allocations" ? 4 : 3);
  },
);
it("switches to saved allocations, keeps roster-only filters out of this view, and restores the roster age filter", () => {
  setup((data) => {
    data.candidates[0] = { ...data.candidates[0], age: 35 };
    data.assignments[0].reviewed_tour_available = false;
    data.assignments[0].reviewed_comment = "Area lead confirmed";
    data.assignments[0].notes = "Planner note only";
  });
  const roster = screen.getByRole("tab", { name: /^Roster\b/ });
  const allocations = screen.getByRole("tab", {
    name: /^Allocations\s*\(1\)$/,
  });
  expect(roster).toHaveAttribute("aria-selected", "true");
  expect(
    screen.queryByRole("button", { name: "Download workbooks (.zip)" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  changeFilter(ageLabel, "unknown");
  expect(shownApplicants()).toEqual(["Guest"]);
  fireEvent.click(allocations);
  expect(allocations).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByLabelText(ageLabel)).toBeNull();
  expect(
    screen.queryByRole("table", { name: "Eligible EOI roster" }),
  ).toBeNull();
  const saved = within(screen.getByRole("row", { name: /Test Volunteer/ }));
  fireEvent.click(saved.getByText("Reviewed · Tour: No · Comment"));
  expect(saved.getByText("Area lead confirmed")).toBeVisible();
  expect(saved.getByRole("cell", { name: "Planner note only" })).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Download workbooks (.zip)" }),
  ).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "Upload workbook (.xlsx)" }),
  ).toBeEnabled();
  expect(saved.getByRole("button", { name: "Edit" })).toBeEnabled();
  expect(saved.getByRole("button", { name: "Remove" })).toBeEnabled();
  fireEvent.click(saved.getByRole("button", { name: "Remove" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(
    dialog.getByRole("button", { name: "Remove allocation" }),
  ).toBeEnabled();
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  fireEvent.click(roster);
  expect(screen.getByLabelText(ageLabel)).toHaveValue("unknown");
  expect(shownApplicants()).toEqual(["Guest"]);
  expect(mutate).not.toHaveBeenCalled();
});
it("keeps saved allocations visible without exposing the availability spreadsheet when export is not permitted", () => {
  setup((data) => {
    data.can_review_availability = false;
  });
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations\b/ }));
  expect(
    screen.getByRole("table", { name: "Saved allocations" }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Download workbooks (.zip)" }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Upload workbook (.xlsx)" }),
  ).toBeNull();
  expect(
    screen.queryByRole("columnheader", { name: "Reviewed availability" }),
  ).toBeNull();
});
it("opens the empty Allocations tab using the keyboard and returns to the roster", async () => {
  setup((data) => {
    data.assignments = [];
  });
  const roster = screen.getByRole("tab", { name: /^Roster\b/ });
  const allocations = screen.getByRole("tab", {
    name: /^Allocations\s*\(0\)$/,
  });
  const user = userEvent.setup();
  roster.focus();
  await user.keyboard("{ArrowRight}");
  expect(allocations).toHaveFocus();
  expect(allocations).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText(/^No allocations\b/i)).toBeVisible();
  await user.keyboard("{ArrowLeft}");
  expect(roster).toHaveFocus();
  expect(roster).toHaveAttribute("aria-selected", "true");
  expect(
    screen.getByRole("table", { name: "Eligible EOI roster" }),
  ).toBeVisible();
});
it("shows the approximate age in the applicant cell without opening filters", () => {
  setup((data) => {
    data.candidates[0] = { ...sample, age: null };
    data.candidates[1].age = 99; // Unlinked applicants cannot expose profile age.
    for (const age of [42, 0]) {
      data.candidates.push({
        ...sample,
        display_name: `Test Age ${age}`,
        submission_id: `eoi-${age}`,
        sevadar_id: `sim-${age}`,
        age,
      });
    }
  });
  for (const [name, age] of [
    ["Test Age 42", "Age (approx.): 42"],
    ["Test Age 0", "Age (approx.): 0"],
    ["Test Volunteer", "Age unknown"],
    ["Test Guest", "Age unknown"],
  ]) {
    const cell = screen.getByText(name).closest("td")!;
    expect(within(cell).getByText(age)).toBeVisible();
  }
  expect(screen.queryByText("Age (approx.): 99")).not.toBeInTheDocument();
});
it("filters by the same non-overlapping age bands as Tour EOIs, keeping unknown ages separate", () => {
  setup((data) => {
    data.candidates[0] = { ...sample, age: null };
    for (const age of [0, 17, 18, 40, 41, 50, 51, 60, 61, 70, 71]) {
      data.candidates.push({
        ...sample,
        display_name: "Test " + age,
        submission_id: "eoi-" + age,
        sevadar_id: "sim-" + age,
        age,
      });
    }
  });
  openMoreFilters();
  const ageSelect = screen.getByRole("combobox", { name: ageLabel });
  expect(
    within(ageSelect).getByRole("option", { name: "Any age" }),
  ).toBeVisible();
  expect(shownApplicants()).toHaveLength(13);
  for (const [label, names] of [
    ["Under 18", ["0", "17"]],
    ["18–40", ["18", "40"]],
    ["41–50", ["41", "50"]],
    ["51–60", ["51", "60"]],
    ["61–70", ["61", "70"]],
    ["Over 70", ["71"]],
    ["Age unknown", ["Guest", "Volunteer"]],
  ] as const) {
    const option = within(ageSelect).getByRole<HTMLOptionElement>("option", {
      name: label,
    });
    changeFilter(ageLabel, option.value);
    expect(shownApplicants()).toEqual(names);
  }
  changeFilter("Source centre", "adelaide");
  expect(shownApplicants()).toEqual(["Guest"]);
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(ageSelect).toHaveValue("");
  expect(shownApplicants()).toHaveLength(13);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("supports one-sided and inclusive custom age bounds and selects only matching applicants", () => {
  setup((data) => {
    data.candidates[0] = { ...sample, age: 21 };
    data.candidates.push({
      ...sample,
      display_name: "Test Older",
      submission_id: "e-3",
      sevadar_id: "s-3",
      age: 65,
    });
  });
  changeFilter(ageLabel, "custom");
  expect(shownApplicants()).toEqual(["Older", "Volunteer"]);
  changeFilter("Maximum age", "21");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  changeFilter("Minimum age", "65"); // reversed bounds normalize to 21–65
  expect(shownApplicants()).toEqual(["Older", "Volunteer"]);
  changeFilter("Maximum age", "");
  expect(shownApplicants()).toEqual(["Older"]);
  fireEvent.click(screen.getByRole("checkbox", { name: "Select this page" }));
  expect(screen.getByLabelText("Select Test Older")).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByLabelText("Select Test Older")).toBeChecked();
  expect(screen.queryByLabelText("Minimum age")).toBeNull();
  expect(shownApplicants()).toEqual(["Guest", "Older", "Volunteer"]);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("shows matched history without expanding, falls back to initials if the photo fails and combines roster filters", async () => {
  const user = userEvent.setup();
  setup();
  const row = applicantRow("Test Volunteer");
  expect(within(row).getByRole("cell", { name: /8 days$/ })).toBeVisible();
  expect(within(row).getByText("Kitchen (Sunday)")).toBeVisible();
  const history = within(row).getByText(tourHistoryLabel).closest("td");
  expect(history).toHaveTextContent("Hall (2026)");
  const photo = within(row).getByRole("img", { name: "Test Volunteer" });
  expect((photo as HTMLImageElement).src).toBe(
    new URL(sample.photo_url, window.location.href).href,
  );
  fireEvent.error(photo);
  expect(within(row).getByText("TV")).toBeVisible();
  const choose = changeFilter;
  const applicant = within(row).getByText(sample.display_name).closest("td");
  expect(applicant).not.toHaveTextContent("Verified EOI");
  expect(applicant).not.toHaveTextContent(sample.external_reference_id);
  await chooseCurrentSeva(user, "Kitchen (Sunday)");
  expectNoCurrentSubArea();
  choose(tourHistoryLabel, "area:Hall");
  fireEvent.click(screen.getByRole("button", { name: "Assigned" }));
  choose("Search people", "12345");
  expect(
    screen.getByRole("checkbox", { name: "Select Test Volunteer" }),
  ).toBeVisible();
  expect(
    screen.queryByRole("checkbox", { name: "Select Test Guest" }),
  ).toBeNull();
  choose("Availability", "yes");
  expect(
    screen.getByText(/No eligible EOIs match these filters/),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  choose("Source centre", "adelaide");
  await chooseCurrentSeva(user, "No local SIMS match");
  expectNoCurrentSubArea();
  expect(
    screen.getByRole("checkbox", { name: "Select Test Guest" }),
  ).toBeVisible();
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("shows current seva leaves and categories while the parent filter includes all leaves", async () => {
  const user = userEvent.setup();
  const maintenance = {
    area: "Maintenance",
    category: "Property",
    role: "SEVADAR",
  };
  const transport = {
    area: "Transport",
    category: "Satsang",
    role: "SEVADAR",
  };
  setup((data) => {
    data.candidates[0] = {
      ...data.candidates[0],
      existing_seva: [
        { ...maintenance, sub_area: "Gardens" },
        { ...transport, sub_area: "Sangat Pickup" },
        { ...transport, sub_area: "Bus", role: "HEAD_SEVADAR" },
        { ...transport, category: "Property", sub_area: "Vehicles" },
      ],
    };
    data.candidates.push(
      {
        ...sample,
        display_name: "Test Property",
        sevadar_id: "s-property",
        submission_id: "e-property",
        existing_seva: [{ ...transport, category: "Property" }],
      },
      {
        ...sample,
        display_name: "Test None",
        sevadar_id: "s-none",
        submission_id: "e-none",
        existing_seva: [],
      },
      {
        ...sample,
        display_name: "Test Unknown",
        sevadar_id: "s-unknown",
        submission_id: "e-unknown",
        existing_seva: null,
      },
    );
  });
  const label = "Current seva";
  const cell = (name: string) =>
    within(applicantRow("Test " + name))
      .getByText(label)
      .closest("td")!;
  const volunteer = cell("Volunteer");
  for (const text of [
    "Gardens (Property)",
    "Sangat Pickup (Sunday)",
    "Bus (Sunday)",
    "Vehicles (Property)",
  ]) {
    expect(within(volunteer).getByText(text)).toBeVisible();
  }
  expect(cell("Property")).toHaveTextContent("Transport (Property)");
  expect(cell("Guest")).toHaveTextContent(/Unavailable$/);
  expect(cell("Unknown")).toHaveTextContent(/Unavailable$/);
  expect(cell("None")).toHaveTextContent(/None recorded$/);
  for (const [name, people] of [
    ["Transport (Property)", ["Property", "Volunteer"]],
    ["Transport (Sunday)", ["Volunteer"]],
    ["Maintenance (Property)", ["Volunteer"]],
    ["None recorded", ["None"]],
    ["Unavailable", ["Guest", "Unknown"]],
    ["No local SIMS match", ["Guest"]],
  ] as const) {
    await chooseCurrentSeva(user, name);
    expect(shownApplicants()).toEqual(people);
  }
}, 20_000);
function setupUsheringRoster() {
  const user = userEvent.setup();
  const ushering = { category: "Satsang", area: "Ushering", role: "SEVADAR" };
  const inside = { ...ushering, sub_area: "Inside Ushering" };
  const outside = { ...ushering, sub_area: "Outside Ushering" };
  setup((data) => {
    const candidate = (
      name: string,
      existing_seva: TourAllocationWorkspace["candidates"][number]["existing_seva"],
    ) => ({
      ...sample,
      display_name: "Test " + name,
      sevadar_id: "s-" + name,
      submission_id: "e-" + name,
      existing_seva,
    });
    data.candidates = [
      candidate("Inside", [inside, { ...inside, role: "HEAD_SEVADAR" }]),
      candidate("Outside", [outside]),
      candidate("Multiple", [outside, { ...inside, category: "Property" }]),
      candidate("Other", [{ ...inside, area: "Reception" }]),
      candidate("Parent only", [ushering]),
      {
        ...data.candidates[1],
        existing_seva: [inside, { ...ushering, sub_area: "Guest only" }],
      },
    ];
    // The Outside volunteer is *allocated* Inside for this tour.
    const eventLabel = "Master Tour / Ushering / Inside Ushering";
    data.targets[0] = {
      ...data.targets[0],
      label: eventLabel,
      sub_area_name: inside.sub_area,
    };
    data.assignments[0] = {
      ...data.assignments[0],
      submission_id: "e-Outside",
      sevadar_id: "s-Outside",
      display_name: "Test Outside",
      target_label: eventLabel,
      sub_area_name: inside.sub_area,
    };
  });
  const parent = screen.getByLabelText("Current seva", { selector: "input" });
  const leafChoices = () => within(screen.getByRole("group", currentSubArea));
  const button = (name: string) => leafChoices().getByRole("button", { name });
  return { user, parent, leafChoices, button };
}
it("filters ordinary seva sub-areas independently of tour allocations", async () => {
  const { user, parent, leafChoices, button } = setupUsheringRoster();
  expect(parent).toHaveAttribute("role", "combobox");
  expectNoCurrentSubArea();
  expect(screen.getByRole("button", { name: /^More filters/ })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  await user.type(parent, "outside");
  expect(
    screen.queryByRole("option", { name: "Reception (Sunday)" }),
  ).toBeNull();
  await user.click(
    await screen.findByRole("option", { name: "Ushering (Sunday)" }),
  );
  expect(leafChoices().getAllByRole("button")).toHaveLength(3);
  expect(button("All sub-areas")).toHaveAttribute("aria-pressed", "true");
  expect(shownApplicants()).toEqual([
    "Inside",
    "Multiple",
    "Outside",
    "Parent only",
  ]);

  await user.click(button("Inside Ushering"));
  expect(button("Inside Ushering")).toHaveAttribute("aria-pressed", "true");
  expect(shownApplicants()).toEqual(["Inside"]);
  const row = within(applicantRow("Test Inside"));
  const cell = row.getByText("Current seva").closest("td")!;
  expect(within(cell).getAllByText("Inside Ushering (Sunday)")).toHaveLength(1);
  await user.click(button("Outside Ushering"));
  expect(shownApplicants()).toEqual(["Multiple", "Outside"]);

  await user.click(button("All sub-areas"));
  expect(parent).toHaveValue("Ushering (Sunday)");
  expect(shownApplicants()).toEqual([
    "Inside",
    "Multiple",
    "Outside",
    "Parent only",
  ]);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("resets the current sub-area when its parent area or service category changes", async () => {
  const { user, leafChoices, button } = setupUsheringRoster();
  await chooseCurrentSeva(user, "Ushering (Sunday)");
  await user.click(button("Outside Ushering"));
  await chooseCurrentSeva(user, "Ushering (Property)");
  expect(button("All sub-areas")).toHaveAttribute("aria-pressed", "true");
  expect(
    leafChoices().queryByRole("button", { name: "Outside Ushering" }),
  ).toBeNull();
  expect(shownApplicants()).toEqual(["Multiple"]);
  await user.click(button("Inside Ushering"));
  // The same named leaf under another parent is a different selection.
  await chooseCurrentSeva(user, "Reception (Sunday)");
  expect(button("All sub-areas")).toHaveAttribute("aria-pressed", "true");
  await user.click(button("Inside Ushering"));
  expect(shownApplicants()).toEqual(["Other"]);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("clears a current sub-area independently and also resets it with all filters", async () => {
  const { user, parent, button } = setupUsheringRoster();
  await chooseCurrentSeva(user, "Reception (Sunday)");
  await user.click(button("Inside Ushering"));
  changeFilter("Source centre", "melbourne");
  await user.click(parent);
  await user.click(screen.getByRole("button", { name: "Clear current seva" }));
  expect(parent).toHaveValue("");
  expectNoCurrentSubArea();
  expect(screen.getByLabelText("Source centre")).toHaveValue("melbourne");
  expect(shownApplicants()).toEqual([
    "Inside",
    "Multiple",
    "Other",
    "Outside",
    "Parent only",
  ]);
  await user.keyboard("{Escape}");
  await chooseCurrentSeva(user, "Ushering (Sunday)");
  await user.click(button("Outside Ushering"));
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expectNoCurrentSubArea();
  expect(shownApplicants()).toEqual([
    "Guest",
    "Inside",
    "Multiple",
    "Other",
    "Outside",
    "Parent only",
  ]);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("searches larger current seva sub-area lists and hides the second control when the leaf just repeats the area", async () => {
  const user = userEvent.setup();
  const facilities = {
    area: "Facilities",
    category: "Property",
    role: "SEVADAR",
  };
  setup((data) => {
    data.candidates = [
      ...Array.from({ length: 6 }, (_, i) => ({
        ...sample,
        display_name: "Test Room " + (i + 1),
        submission_id: "e-room-" + i,
        sevadar_id: "s-room-" + i,
        existing_seva: [{ ...facilities, sub_area: "Room " + (i + 1) }],
      })),
      {
        ...sample,
        display_name: "Test Library",
        existing_seva: [
          { ...facilities, area: "Library", sub_area: "Library" },
        ],
      },
    ];
  });
  await chooseCurrentSeva(user, "Facilities (Property)");
  expect(screen.queryByRole("group", currentSubArea)).toBeNull();
  const leaf = screen.getByLabelText(currentSubArea.name, {
    selector: "input",
  });
  expect(leaf).toHaveAttribute("role", "combobox");
  await user.type(leaf, "6");
  const list = within(await screen.findByRole("listbox"));
  expect(list.queryByRole("option", { name: "Room 1" })).toBeNull();
  await user.click(list.getByRole("option", { name: "Room 6" }));
  expect(shownApplicants()).toEqual(["Room 6"]);
  await chooseCurrentSeva(user, "Library (Property)");
  expectNoCurrentSubArea();
  expect(shownApplicants()).toEqual(["Library"]);
  await chooseCurrentSeva(user, "Facilities (Property)");
  expect(shownApplicants()).toHaveLength(6);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("preselects the only allocated area and lets the planner cancel without removing it", async () => {
  setup();
  fireEvent.click(screen.getByLabelText("Select Test Volunteer"));
  fireEvent.click(screen.getByLabelText("Select Test Guest"));
  const open = screen.getByRole("button", { name: "Deallocate selected" });
  fireEvent.click(open);
  const dialog = within(
    screen.getByRole("dialog", { name: "Deallocate selected people" }),
  );
  expect(dialog.getByLabelText("Seva area to remove")).toHaveValue("t-1");
  expect(
    dialog.getByRole("button", { name: "Deallocate 1 allocation" }),
  ).toBeEnabled();
  expect(mutate).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  await waitFor(() =>
    expect(
      screen.queryByRole("dialog", { name: "Deallocate selected people" }),
    ).toBeNull(),
  );
  expect(mutate).not.toHaveBeenCalled();
  expect(screen.getByLabelText("Select Test Volunteer")).toBeChecked();
  expect(screen.getByLabelText("Select Test Guest")).toBeChecked();
}, 20_000);
it("deallocates only the confirmed area of the selected people, using their saved IDs and versions", async () => {
  setup((data) => {
    data.candidates.push({
      ...sample,
      display_name: "Test Untouched",
      submission_id: "e-3",
      sevadar_id: "s-3",
    });
    const original = data.assignments[0];
    data.assignments.push(
      {
        ...original,
        id: "a-guest",
        sevadar_id: null,
        submission_id: "e-2",
        display_name: "Test Guest",
        version: 7,
      },
      {
        ...original,
        id: "a-other-area",
        target_id: "t-2",
        target_label: "Bus",
        version: 4,
      },
      {
        ...original,
        id: "a-unselected",
        submission_id: "e-3",
        sevadar_id: "s-3",
        display_name: "Test Untouched",
        version: 9,
      },
    );
  });
  fireEvent.click(screen.getByLabelText("Select Test Volunteer"));
  fireEvent.click(screen.getByLabelText("Select Test Guest"));
  fireEvent.click(screen.getByRole("button", { name: "Deallocate selected" }));
  const dialog = within(
    screen.getByRole("dialog", { name: "Deallocate selected people" }),
  );
  const area = dialog.getByLabelText("Seva area to remove");
  expect(area).toHaveValue("");
  fireEvent.change(area, { target: { value: "t-2" } });
  expect(
    dialog.getByRole("button", { name: "Deallocate 1 allocation" }),
  ).toBeEnabled();
  fireEvent.change(area, { target: { value: "t-1" } });
  expect(mutate).not.toHaveBeenCalled();
  fireEvent.click(
    dialog.getByRole("button", { name: "Deallocate 2 allocations" }),
  );
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(1));
  const [request] = mutate.mock.calls[0];
  expect(request).toEqual({
    action: "bulk-delete",
    body: {
      target_id: "t-1",
      assignments: expect.arrayContaining([
        { id: "a-1", version: 1 },
        { id: "a-guest", version: 7 },
      ]),
    },
  });
  expect(request.body.assignments).toHaveLength(2);
}, 20_000);
it("filters Last Tour sub-areas under the selected area and clears stale choices", () => {
  setup((data) => {
    data.candidates[0] = {
      ...sample,
      tour_seva_history: [
        { area: "Ushering", year: 2026, sub_areas: ["Inside", "Outside"] },
        { area: "Ushering", year: 2025, sub_areas: ["Inside"] },
      ],
    };
    data.candidates[1].tour_seva_history = [
      { area: "Ushering", year: 2025, sub_areas: ["Private"] },
    ];
    data.candidates.push({
      ...sample,
      display_name: "Test Other",
      submission_id: "other-eoi",
      sevadar_id: "other-sim",
      tour_seva_history: [
        { area: "Ushering", year: 2026, sub_areas: ["Outside"] },
        { area: "Security", year: 2025, sub_areas: ["Inside", "Gate"] },
      ],
    });
  });
  const subArea = "Last Tour sub-area";
  openMoreFilters();
  expect(screen.getByRole("combobox", { name: subArea })).toBeDisabled();
  changeFilter(tourHistoryLabel, "area:Ushering");
  const menu = screen.getByRole("combobox", { name: subArea });
  expect(
    within(menu)
      .getAllByRole("option")
      .map((o) => o.textContent),
  ).toEqual(["All sub-areas", "Inside", "Outside"]);
  changeFilter(subArea, "Inside");
  expect(shownApplicants()).toEqual(["Volunteer"]);
  expect(screen.getByText("Ushering / Inside, Outside (2026)")).toBeVisible();
  expect(screen.getByText("Ushering / Inside (2025)")).toBeVisible();
  changeFilter(tourHistoryLabel, "area:Security");
  expect(menu).toHaveValue("");
  expect(shownApplicants()).toEqual(["Other"]);
  changeFilter(subArea, "Gate");
  fireEvent.click(screen.getByRole("button", { name: /Fewer filters/ }));
  fireEvent.click(
    screen.getByRole("button", {
      name: "Remove filter: Last Tour Seva: Security / Gate",
    }),
  );
  expect(shownApplicants()).toEqual(["Guest", "Other", "Volunteer"]);
}, 20_000);
it("filters last-tour history by area and distinguishes missing, empty and unlinked history", () => {
  setup((data) => {
    for (const { name, history } of [
      { name: "Same", history: [{ area: "Hall", year: 2025 }] },
      { name: "Incomplete", history: [{ area: null, year: 2025 }] },
      { name: "None", history: [] },
    ]) {
      data.candidates.push({
        ...sample,
        display_name: "Test " + name,
        submission_id: "eoi-" + name,
        sevadar_id: "sim-" + name,
        tour_seva_history: history,
      });
    }
  });
  const label = tourHistoryLabel;
  changeFilter(label, "area:Hall");
  expect(shownApplicants()).toEqual(["Same", "Volunteer"]);
  const options = within(
    screen.getByRole("combobox", { name: label }),
  ).getAllByRole("option");
  expect(options.map((option) => option.textContent)).toEqual([
    "All",
    "Hall",
    "None recorded",
    "Area not recorded",
    "Unavailable",
    "No local SIMS match",
  ]);
  for (const [value, name, text] of [
    ["missing-area", "Incomplete", "Area not recorded (2025)"],
    ["none", "None", "None recorded"],
    ["unmatched", "Guest", "Unavailable"],
  ]) {
    changeFilter(label, value);
    expect(shownApplicants()).toEqual([name]);
    const row = screen.getByLabelText("Select Test " + name).closest("tr")!;
    expect(within(row).getByText(label).closest("td")?.textContent).toBe(
      label + text,
    );
  }
}, 20_000);
it("shows areas with their years, preserves repeat service across years and filters by area alone", () => {
  setup((data) => {
    data.candidates[0] = {
      ...data.candidates[0],
      tour_seva_history: [
        { area: "Cleaning", year: 2026 },
        { area: "Security", year: 2026 },
        { area: "Cleaning", year: 2025 },
        { area: null, year: 2025 },
      ],
    };
    // Even if a mismatched feed includes history, don't expose it on an unlinked row.
    data.candidates[1] = {
      ...data.candidates[1],
      tour_seva_history: [{ area: "Guest-only area", year: 2026 }],
    };
    data.candidates.push({
      ...sample,
      display_name: "Test None",
      submission_id: "eoi-none",
      sevadar_id: "sim-none",
      last_tour_areas: ["Legacy area"],
      tour_seva_history: [],
    });
  });
  const label = tourHistoryLabel;
  expect(screen.getByRole("columnheader", { name: label })).toBeVisible();
  const historyCell = (name: string) =>
    within(screen.getByLabelText("Select Test " + name).closest("tr")!)
      .getByText(label)
      .closest("td")!;
  const cell = historyCell("Volunteer");
  for (const area of [
    "Cleaning (2026)",
    "Security (2026)",
    "Cleaning (2025)",
    "Area not recorded (2025)",
  ]) {
    expect(within(cell).getByText(area)).toBeVisible();
  }
  expect(cell).not.toHaveTextContent(
    /Legacy area|2024|Portables|Winter Tour|SEVADAR/i,
  );
  expect(historyCell("None")).toHaveTextContent(/None recorded$/);
  expect(historyCell("Guest")).toHaveTextContent(/Unavailable$/);
  changeFilter(label, "");
  const filter = within(screen.getByRole("combobox", { name: label }));
  expect(filter.queryByRole("option", { name: "Guest-only area" })).toBeNull();
  expect(filter.queryByRole("option", { name: "Legacy area" })).toBeNull();
  expect(filter.queryByRole("option", { name: /202[56]/ })).toBeNull();
  for (const [name, expectedApplicant] of [
    ["Cleaning", "Volunteer"],
    ["Security", "Volunteer"],
    ["Area not recorded", "Volunteer"],
    ["None recorded", "None"],
    ["No local SIMS match", "Guest"],
  ]) {
    const option = filter.getByRole<HTMLOptionElement>("option", { name });
    changeFilter(label, option.value);
    expect(shownApplicants()).toEqual([expectedApplicant]);
  }
}, 20_000);
it("does not substitute unbounded legacy history when windowed history is unavailable", () => {
  setup((data) => {
    const linked = data.candidates[0];
    linked.last_tour_areas = ["Legacy area"];
    // Also simulate an older server that omits the field entirely.
    const olderResponse = {
      ...linked,
      display_name: "Test Legacy",
      submission_id: "e-legacy",
      sevadar_id: "s-legacy",
    };
    Reflect.deleteProperty(olderResponse, "tour_seva_history");
    data.candidates.push(olderResponse);
    linked.tour_seva_history = null;
  });
  for (const name of ["Volunteer", "Legacy"]) {
    const row = screen.getByLabelText("Select Test " + name).closest("tr")!;
    const cell = within(row).getByText(tourHistoryLabel).closest("td")!;
    expect(cell).toHaveTextContent("Unavailable");
    expect(cell).not.toHaveTextContent(/Legacy area|2024/);
  }
  openMoreFilters();
  expect(
    within(
      screen.getByRole("combobox", { name: tourHistoryLabel }),
    ).queryByRole("option", {
      name: "Legacy area",
    }),
  ).toBeNull();
  changeFilter(tourHistoryLabel, "none");
  expect(shownApplicants()).toEqual([]);
  const unavailable = within(
    screen.getByRole("combobox", { name: tourHistoryLabel }),
  ).getByRole<HTMLOptionElement>("option", { name: "Unavailable" });
  changeFilter(tourHistoryLabel, unavailable.value);
  expect(shownApplicants()).toEqual(["Guest", "Legacy", "Volunteer"]);
  changeFilter(tourHistoryLabel, "unmatched");
  expect(shownApplicants()).toEqual(["Guest"]);
}, 20_000);
it("shows an interstate applicant's contact name and phone even without a local SIMS match", () => {
  setup((data) => {
    Object.assign(data.candidates[1], {
      display_name: "Example Volunteer",
      first_name: "Example",
      last_name: "Volunteer",
      phone_number: "+61 491 570 006",
    });
  });
  changeFilter("Search people", "example");
  const row = applicantRow("Example Volunteer");
  expect(within(row).getByText("Example Volunteer")).toBeVisible();
  expect(within(row).getByText("+61 491 570 006")).toBeVisible();
  fireEvent.click(within(row).getByText("Guest submission ID"));
  expect(within(row).getByText("e-2")).toBeVisible();
  expect(within(row).getByText(/No local SIMS match/)).toBeVisible();
  expect(screen.queryByLabelText("Select Test Volunteer")).toBeNull();
  const table = within(
    screen.getByRole("table", { name: "Eligible EOI roster" }),
  );
  expect(table.getAllByRole("row")).toHaveLength(2);
  changeFilter("Search people", "e-2");
  expect(table.getAllByRole("row")).toHaveLength(2);
  expect(
    within(table.getAllByRole("row")[1]).getByText("Example Volunteer"),
  ).toBeVisible();
});
it("puts attendance in its own table column, keeping zero distinct from missing history", () => {
  attendanceRoster();
  const roster = within(
    screen.getByRole("table", { name: "Eligible EOI roster" }),
  );
  const header = roster.getByRole("columnheader", { name: attendanceLabel });
  const position = roster.getAllByRole("columnheader").indexOf(header);
  for (const [name, expected] of [
    ["Volunteer", "8 days"],
    ["Zero", "0 days"],
    ["One", "1 day"],
    ["Guest", "Unavailable"],
    ["Unknown", "Unavailable"],
  ]) {
    const row = applicantRow("Test " + name);
    const cell = within(row).getAllByRole("cell")[position];
    expect(cell).toHaveTextContent(new RegExp(expected + "$"));
    expect(within(cell).queryByText("Test " + name)).toBeNull();
  }
});
it.each([
  ["gt", "1", ["Interstate", "Volunteer"]],
  ["gte", "1", ["Interstate", "One", "Volunteer"]],
  ["lt", "1", ["Zero"]],
  ["lte", "1", ["One", "Zero"]],
  ["eq", "0", ["Zero"]],
  ["unavailable", "", ["Guest", "Unknown"]],
] as const)(
  "applies the %s attendance comparison without treating missing as zero",
  workflowBudget,
  (operator, count, names) => {
    attendanceRoster();
    changeFilter(attendanceLabel, operator);
    if (count) {
      expect(shownApplicants()).toEqual([
        "Interstate",
        "One",
        "Volunteer",
        "Zero",
      ]);
      changeFilter("Attendance count", count);
    }
    expect(shownApplicants()).toEqual(names);
  },
);
it("keeps Adelaide applicants with attendance and excludes only those missing it while that filter is active", () => {
  attendanceRoster();
  changeFilter("Source centre", "adelaide");
  expect(shownApplicants()).toEqual(["Guest", "Interstate", "Unknown"]);
  changeFilter(attendanceLabel, "between");
  expect(shownApplicants()).toEqual(["Interstate"]);
  changeFilter("Attendance upper count", "0");
  expect(shownApplicants()).toEqual([]);
  changeFilter(attendanceLabel, "unavailable");
  expect(shownApplicants()).toEqual(["Guest", "Unknown"]);
  changeFilter(attendanceLabel, "");
  expect(shownApplicants()).toEqual(["Guest", "Interstate", "Unknown"]);
}, 20_000);
it("keeps both ends of an attendance range and selects only table rows matching both attendance and centre", () => {
  attendanceRoster();
  changeFilter(attendanceLabel, "between");
  changeFilter("Attendance count", "1");
  changeFilter("Attendance upper count", "8");
  expect(shownApplicants()).toEqual(["Interstate", "One", "Volunteer"]);
  changeFilter("Source centre", "melbourne");
  expect(shownApplicants()).toEqual(["One", "Volunteer"]);
  const table = within(
    screen.getByRole("table", { name: "Eligible EOI roster" }),
  );
  const selectAll = screen.getByRole("checkbox", {
    name: "Select this page",
  });
  fireEvent.click(selectAll);
  expect(
    table.getByRole("checkbox", { name: "Select Test One" }),
  ).toBeChecked();
  expect(
    table.getByRole("checkbox", { name: "Select Test Volunteer" }),
  ).toBeChecked();
  expect(screen.getByRole("button", { name: "Assign selected" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByRole("combobox", { name: attendanceLabel })).toHaveValue(
    "",
  );
  expect(screen.getByLabelText("Source centre")).toHaveValue("");
  expect(selectAll).not.toBeChecked();
  expect(shownApplicants()).toEqual([
    "Guest",
    "Interstate",
    "One",
    "Unknown",
    "Volunteer",
    "Zero",
  ]);
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);
it("opens an inline area picker for a third distinct area, without duplicating an earlier EOI's area", async () => {
  setup((data) => {
    data.targets.push({
      id: "t-3",
      label: "Welcome desk",
      required_count: 3,
      assigned_count: 1,
    });
    data.assignments.push({
      ...data.assignments[0],
      id: "a-2",
      submission_id: "prior-eoi",
      target_id: "t-3",
      target_label: "Welcome desk",
    });
  });
  fireEvent.click(screen.getByLabelText("Select Test Guest"));
  fireEvent.click(
    screen.getByRole("button", { name: "Assign seva to Test Volunteer" }),
  );
  expect(screen.getByLabelText("Select Test Guest")).toBeChecked();
  expect(screen.queryByLabelText("Placement type")).toBeNull();
  const user = userEvent.setup();
  const picker = screen.getByRole("combobox", { name: "Seva area" });
  expect(picker).toHaveAttribute("aria-expanded", "true");
  expect(
    await screen.findByRole("option", { name: /^Hall.*already assigned/i }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    screen.getByRole("option", { name: /^Welcome desk.*already assigned/i }),
  ).toHaveAttribute("aria-disabled", "true");
  await user.click(
    screen.getByRole("option", { name: /^Bus.*2 places left/i }),
  );
  expect(picker).toHaveAttribute("aria-expanded", "false");
  expect(picker).toHaveValue("Bus");
  expect(mutate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Assign seva" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith({
      action: "create",
      body: {
        target_id: "t-2",
        role: "SEVADAR",
        notes: "",
        submission_id: "e-1",
      },
    }),
  );
}, 20_000);
it("allows over-demand areas for a group but still blocks duplicate placements", async () => {
  setup((data) => {
    data.targets.push(
      { id: "t-3", label: "Reception", required_count: 3, assigned_count: 2 },
      { id: "t-4", label: "Cloakroom", required_count: 1, assigned_count: 1 },
    );
  });
  fireEvent.click(screen.getByRole("checkbox", { name: "Select this page" }));
  fireEvent.click(screen.getByRole("button", { name: "Assign selected" }));
  expect(screen.queryByLabelText("Placement type")).toBeNull();
  const user = userEvent.setup();
  const editor = within(
    await screen.findByRole("dialog", { name: "Assign selected applicants" }),
  );
  const picker = editor.getByRole("combobox", { name: "Seva area" });
  await user.click(picker);
  const options = await sevaAreaOptions();
  expect(
    options.getByRole("option", { name: /^Hall.*already assigned/i }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    options.getByRole("option", { name: /^Reception.*needs 2 places/i }),
  ).not.toHaveAttribute("aria-disabled", "true");
  expect(
    options.getByRole("option", { name: /^Cloakroom.*Demand met/i }),
  ).not.toHaveAttribute("aria-disabled", "true");
  expect(
    options.getByRole("option", { name: /^Bus.*2 places left/i }),
  ).not.toHaveAttribute("aria-disabled", "true");
  await user.keyboard("{Escape}");
  expect(picker).toHaveAttribute("aria-expanded", "false");
  expect(picker).toHaveValue("");
  expect(editor.getByRole("button", { name: "Assign seva" })).toBeDisabled();
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);

it("offers a single roster table without a layout switcher and retains hidden selections after a centre change", () => {
  setup();
  const roster = screen.getByRole("table", { name: "Eligible EOI roster" });
  expect(roster).toBeVisible();
  expect(screen.queryByRole("group", { name: "Allocation view" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: /^(Table|Board|Split)$/i }),
  ).toBeNull();
  fireEvent.click(within(roster).getByLabelText("Select Test Volunteer"));
  fireEvent.change(screen.getByLabelText("Source centre"), {
    target: { value: "adelaide" },
  });
  expect(within(roster).queryByLabelText("Select Test Volunteer")).toBeNull();
  expect(within(roster).getByLabelText("Select Test Guest")).not.toBeChecked();
  const selection = within(
    screen.getByRole("group", { name: "Roster selection" }),
  );
  expect(selection.getByRole("status")).toHaveTextContent(
    "1 selected · 1 hidden by current filters",
  );
  expect(
    screen.queryByRole("heading", { name: /Assign seva to .*selected/ }),
  ).toBeNull();
  fireEvent.click(selection.getByRole("button", { name: "Assign selected" }));
  expect(
    screen.getByRole("form", { name: "Assign seva to 1 selected" }),
  ).toHaveAccessibleDescription(/1 outside the current filters/);
  expect(screen.getByLabelText("Source centre")).toHaveValue("adelaide");
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);

it("opens a nonmodal editor without replacing the row trigger, and returns to it on cancel", async () => {
  setup();
  const row = applicantRow("Test Volunteer");
  const trigger = within(row).getByRole("button", {
    name: "Assign seva to Test Volunteer",
  });
  fireEvent.click(trigger);
  const dialog = await screen.findByRole("dialog", {
    name: /Test Volunteer/,
  });
  expect(dialog).not.toHaveAttribute("aria-modal", "true");
  expect(row).toContainElement(trigger);
  expect(trigger).toBeVisible();
  const editor = within(dialog).getByRole("form", {
    name: "Assign seva to Test Volunteer",
  });
  expect(row).not.toContainElement(editor);
  const user = userEvent.setup();
  const area = within(editor).getByRole("combobox", { name: "Seva area" });
  const options = await sevaAreaOptions();
  await user.click(
    options.getByRole("option", { name: /^Bus.*2 places left/i }),
  );
  expect(
    within(editor).queryByRole("textbox", {
      name: "Allocation notes (optional)",
    }),
  ).toBeNull();
  fireEvent.click(within(editor).getByRole("button", { name: /add note/i }));
  fireEvent.change(
    within(editor).getByLabelText("Allocation notes (optional)"),
    { target: { value: "Reviewed" } },
  );
  expect(
    within(editor).getByLabelText("Allocation notes (optional)"),
  ).toHaveValue("Reviewed");
  expect(area).toHaveValue("Bus");
  expect(mutate).not.toHaveBeenCalled();
  fireEvent.click(within(editor).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("combobox", { name: "Seva area" })).toBeNull();
  await waitFor(() => expect(trigger).toHaveFocus());
  fireEvent.click(trigger);
  expect(screen.getByRole("combobox", { name: "Seva area" })).toHaveValue("");
  await sevaAreaOptions();
  expect(
    screen.queryByRole("textbox", { name: "Allocation notes (optional)" }),
  ).toBeNull();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("listbox", { name: "Seva areas" })).toBeNull();
  expect(
    screen.getByRole("form", { name: "Assign seva to Test Volunteer" }),
  ).toBeVisible();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog", { name: /Test Volunteer/ })).toBeNull();
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(mutate).not.toHaveBeenCalled();
}, 20_000);

it("opens one searchable picker for many areas and commits the intended path only after a separate save", async () => {
  const user = userEvent.setup();
  setup((data) => {
    const areas = [
      ...Array.from({ length: 32 }, (_, i) => `Other / Area ${i + 1}`),
      "North / Welcome desk",
      "South / Welcome desk",
    ];
    data.targets.push(
      ...areas.map((label, i) => ({
        id: String(i),
        label,
        required_count: 2,
        assigned_count: 0,
      })),
    );
  });
  fireEvent.click(
    within(applicantRow("Test Guest")).getByRole("button", {
      name: "Assign seva to Test Guest",
    }),
  );
  const editor = within(
    screen.getByRole("form", { name: "Assign seva to Test Guest" }),
  );
  const search = editor.getByRole<HTMLInputElement>("combobox", {
    name: "Seva area",
  });
  expect(search).toHaveAttribute("aria-expanded", "true");
  const list = await sevaAreaOptions();
  expect(list.getByRole("option", { name: /^Bus/i })).toBeVisible();
  await user.click(search);
  await user.paste("no such area");
  await waitFor(() => expect(list.queryAllByRole("option")).toHaveLength(0));
  expect(await screen.findByText("No matching areas.")).toBeVisible();
  expect(mutate).not.toHaveBeenCalled();
  await user.clear(search);
  await user.paste("WELCOME");
  expect(
    await list.findByRole("option", {
      name: /North.*Welcome desk|Welcome desk.*North/i,
    }),
  ).toBeVisible();
  expect(
    list.getByRole("option", {
      name: /South.*Welcome desk|Welcome desk.*South/i,
    }),
  ).toBeVisible();
  expect(list.getAllByRole("option")).toHaveLength(2);
  await user.clear(search);
  await user.paste("desk south");
  await waitFor(() => expect(list.getAllByRole("option")).toHaveLength(1));
  await user.keyboard("{ArrowDown}{Enter}");
  expect(search).toHaveAttribute("aria-expanded", "false");
  expect(search).toHaveValue("Welcome desk");
  const save = editor.getByRole("button", { name: "Assign seva" });
  expect(save).toBeEnabled();
  expect(mutate).not.toHaveBeenCalled();
  // Browsing for a replacement doesn't change the draft until an option is chosen.
  await user.click(search);
  await user.type(search, "North", {
    initialSelectionStart: 0,
    initialSelectionEnd: search.value.length,
  });
  expect(
    await screen.findByRole("option", { name: /Welcome desk.*North/i }),
  ).toBeVisible();
  await user.keyboard("{Escape}");
  expect(search).toHaveValue("Welcome desk");
  expect(save).toBeEnabled();
  expect(mutate).not.toHaveBeenCalled();
  await user.selectOptions(
    editor.getByRole("combobox", { name: "Seva role" }),
    "SECOND_INCHARGE",
  );
  await user.click(save);
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith({
      action: "create",
      body: {
        submission_id: "e-2",
        target_id: "33",
        notes: "",
        role: "SECOND_INCHARGE",
      },
    }),
  );
  expect(mutate).toHaveBeenCalledTimes(1);
}, 20_000);

it("can start with a role in an unassigned row without allocating until an area is saved", async () => {
  const user = userEvent.setup();
  setup();
  const guest = within(applicantRow("Test Guest"));
  const idleRole = guest.getByRole("combobox", {
    name: "Role for new allocation for Test Guest",
  });
  expect(idleRole).toHaveValue("SEVADAR");
  await user.selectOptions(idleRole, "SECONDARY");
  const draft = within(
    screen.getByRole("form", { name: "Assign seva to Test Guest" }),
  );
  expect(draft.getByRole("combobox", { name: "Seva role" })).toHaveValue(
    "SECONDARY",
  );
  const save = draft.getByRole("button", { name: "Assign seva" });
  expect(save).toBeDisabled();
  expect(mutate).not.toHaveBeenCalled();
  await user.click(draft.getByRole("button", { name: "Show seva areas" }));
  const options = await sevaAreaOptions();
  await user.click(options.getByRole("option", { name: /^Hall/ }));
  expect(mutate).not.toHaveBeenCalled();
  await user.click(save);
  expect(mutate).toHaveBeenCalledExactlyOnceWith({
    action: "create",
    body: {
      submission_id: "e-2",
      target_id: "t-1",
      role: "SECONDARY",
      notes: "",
    },
  });
}, 20_000);

it("edits the placement chosen from the applicant’s row and submits only its revision and notes", async () => {
  const user = userEvent.setup();
  setup((data) => {
    data.assignments[0].notes = "Keep the hall notes";
    data.assignments.push({
      ...data.assignments[0],
      id: "a-bus",
      target_id: "t-2",
      target_label: "Bus",
      role: "HEAD_SEVADAR",
      notes: "Keep the bus notes",
      version: 7,
    });
    data.targets[1].assigned_count = 1;
    data.targets.push({
      id: "t-3",
      label: "Welcome desk",
      required_count: 2,
      assigned_count: 0,
    });
  });
  const applicant = within(applicantRow("Test Volunteer"));
  const bus = within(
    applicant.getByRole("group", { name: "Saved allocation: Bus" }),
  );
  expect(bus.getByText("Head Incharge")).toBeVisible();
  expect(applicant.queryByRole("combobox")).toBeNull();
  const editBus = bus.getByRole("button", {
    name: "Edit Bus for Test Volunteer",
  });
  await user.click(editBus);
  const edit = () =>
    within(
      screen.getByRole("form", {
        name: "Edit allocation for Test Volunteer",
      }),
    );
  expect(edit().getByRole("combobox", { name: "Seva area" })).toHaveValue(
    "Bus",
  );
  expect(edit().getByRole("combobox", { name: "Seva role" })).toHaveValue(
    "HEAD_SEVADAR",
  );
  await user.selectOptions(
    edit().getByRole("combobox", { name: "Seva role" }),
    "SECOND_INCHARGE",
  );
  expect(mutate).not.toHaveBeenCalled();
  await user.click(edit().getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(editBus).toHaveFocus());
  expect(bus.getByText("Head Incharge")).toBeVisible();
  await user.click(editBus);
  await user.click(edit().getByRole("button", { name: "Show seva areas" }));
  const choices = await sevaAreaOptions();
  expect(
    choices.getByRole("option", { name: /^Hall.*already assigned/i }),
  ).toHaveAttribute("aria-disabled", "true");
  await user.click(choices.getByRole("option", { name: /^Welcome desk/ }));
  await user.selectOptions(
    edit().getByRole("combobox", { name: "Seva role" }),
    "THIRD_INCHARGE",
  );
  expect(mutate).not.toHaveBeenCalled();
  await user.click(edit().getByRole("button", { name: "Save changes" }));
  expect(mutate).toHaveBeenCalledExactlyOnceWith({
    action: "update",
    id: "a-bus",
    body: {
      target_id: "t-3",
      notes: "Keep the bus notes",
      role: "THIRD_INCHARGE",
      version: 7,
    },
  });
  const hall = within(
    applicant.getByRole("group", { name: "Saved allocation: Hall" }),
  );
  expect(hall.getByText("Sevadar")).toBeVisible();
}, 20_000);

it("shows only the sub-area in both allocation tables without merging placements or splitting a literal slash", () => {
  const leaf = "Housekeeping - Toilets / Caretaker";
  const paths = [
    `Master Tour / ${leaf} / ${leaf}`,
    `Master Tour / Cleaning / ${leaf}`,
  ];
  setup((data) => {
    data.targets[0].label = paths[0];
    data.targets[0].sub_area_name = leaf;
    data.targets[1].label = paths[1];
    data.assignments[0].target_label = paths[0];
    data.assignments[0].sub_area_name = leaf;
    data.assignments.push({
      ...data.assignments[0],
      id: "second-placement",
      target_id: data.targets[1].id,
      target_label: paths[1],
      sub_area_name: undefined, // Older API response: parse the hierarchy, not the name.
      role: "HEAD_SEVADAR",
    });
  });
  const roster = within(
    screen.getByRole("table", { name: "Eligible EOI roster" }),
  );
  const person = within(roster.getByRole("row", { name: /Test Volunteer/ }));
  expect(person.getAllByText(leaf)).toHaveLength(2);
  for (const [index, path] of paths.entries()) {
    const placement = within(
      person.getByRole("group", { name: `Saved allocation: ${path}` }),
    );
    expect(placement.queryByRole("combobox")).toBeNull();
    expect(
      placement.getByText(index === 0 ? "Sevadar" : "Head Incharge"),
    ).toBeVisible();
    expect(person.queryByText(path)).toBeNull();
    expect(
      placement.getByRole("button", {
        name: `Edit ${path} for Test Volunteer`,
      }),
    ).toHaveTextContent("Edit");
    expect(
      person.getByRole("button", {
        name: `Remove ${path} from Test Volunteer`,
      }),
    ).toBeEnabled();
  }
  fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
  const saved = within(
    screen.getByRole("table", { name: "Saved allocations" }),
  );
  expect(saved.getAllByText(leaf)).toHaveLength(2);
  expect(saved.getAllByRole("button", { name: "Remove" })).toHaveLength(2);
  for (const path of paths) {
    expect(saved.queryByText(path)).toBeNull();
    expect(saved.getByTitle(path).textContent).toBe(leaf);
  }
});
