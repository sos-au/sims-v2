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
const attendanceLabel = "Attendance (last 12 months)";
const tourHistoryLabel = "Last Tour Seva";
function openMoreFilters() {
  const more = screen.queryByRole("button", { name: /^More filters/ });
  if (more) fireEvent.click(more);
}
const changeFilter = (label: string, value: string) => {
  if ([attendanceLabel, "Age (approx.)", tourHistoryLabel].includes(label))
    openMoreFilters();
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
};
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
  expect(
    screen.getByRole("combobox", { name: "Allocation status" }),
  ).toBeVisible();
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
  fireEvent.click(screen.getByRole("button", { name: "Fewer filters (1)" }));
  expect(
    screen.getByRole("button", {
      name: "Remove filter: Attendance: 1200–1400 days",
    }),
  ).toBeVisible();
});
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
  const guest = screen.getByRole("row", { name: /Select Test Guest/ });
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
});
it("shows saved placement counts instead of unknown eligibility for archived events", () => {
  setup((data) => {
    data.events[0].archived = true;
    data.candidates = [];
    data.assignments[0].source_location_slug = "adelaide";
  });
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
function shownApplicants() {
  return screen
    .queryAllByRole("checkbox", { name: /^Select Test / })
    .map((box) => box.getAttribute("aria-label")!.slice("Select Test ".length))
    .sort();
}
const ageLabel = "Age (approx.)";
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
});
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
});
it("shows matched history without expanding, falls back to initials if the photo fails and combines roster filters", async () => {
  const user = userEvent.setup();
  setup();
  const row = screen.getByRole("row", { name: /Select Test Volunteer/ });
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
  choose("Allocation status", "assigned");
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
});
it("shows current seva leaves and categories while the parent filter includes all leaves", async () => {
  const user = userEvent.setup();
  const maintenance = {
    area: "Maintenance",
    category: "Property",
    role: "SEVADAR",
  };
  const transport = { area: "Transport", category: "Satsang", role: "SEVADAR" };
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
    within(screen.getByLabelText("Select Test " + name).closest("tr")!)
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
});
it("filters ordinary seva sub-areas on the roster by the same parent and category, independently of tour allocations", async () => {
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
    };
    data.assignments[0] = {
      ...data.assignments[0],
      submission_id: "e-Outside",
      sevadar_id: "s-Outside",
      display_name: "Test Outside",
      target_label: eventLabel,
    };
  });
  const parent = screen.getByLabelText("Current seva", { selector: "input" });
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
  const leafChoices = () => within(screen.getByRole("group", currentSubArea));
  const button = (name: string) => leafChoices().getByRole("button", { name });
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
  const row = within(screen.getByRole("row", { name: /Select Test Inside/ }));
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
});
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
});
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
});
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
});
it("filters last-tour history by area only and distinguishes missing, empty and unlinked history", () => {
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
  const options = within(screen.getByLabelText(label)).getAllByRole("option");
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
});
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
  const filter = within(screen.getByLabelText(label));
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
});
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
    within(screen.getByLabelText(tourHistoryLabel)).queryByRole("option", {
      name: "Legacy area",
    }),
  ).toBeNull();
  changeFilter(tourHistoryLabel, "none");
  expect(shownApplicants()).toEqual([]);
  const unavailable = within(
    screen.getByLabelText(tourHistoryLabel),
  ).getByRole<HTMLOptionElement>("option", { name: "Unavailable" });
  changeFilter(tourHistoryLabel, unavailable.value);
  expect(shownApplicants()).toEqual(["Guest", "Legacy", "Volunteer"]);
  changeFilter(tourHistoryLabel, "unmatched");
  expect(shownApplicants()).toEqual(["Guest"]);
});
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
  const row = screen.getByRole("row", { name: /Select Example Volunteer/ });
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
    const row = roster.getByRole("row", {
      name: new RegExp("Select Test " + name),
    });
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
});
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
  expect(screen.getByLabelText(attendanceLabel)).toHaveValue("");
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
});
it("focuses a named editor and allows a third distinct area, without duplicating an earlier EOI's area", async () => {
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
  expect(
    screen.getByRole("heading", { name: "Assign seva to Test Volunteer" }),
  ).toHaveFocus();
  expect(screen.getByLabelText("Select Test Guest")).toBeChecked();
  expect(screen.queryByLabelText("Placement type")).toBeNull();
  const user = userEvent.setup();
  const picker = screen.getByRole("combobox", { name: "Seva area" });
  expect(picker).toHaveAttribute("aria-expanded", "false");
  await user.click(picker);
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
});
it("shows why an area cannot take the whole selected group and offers only areas with room for everyone", async () => {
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
  const picker = screen.getByRole("combobox", { name: "Seva area" });
  await user.click(picker);
  expect(
    await screen.findByRole("option", { name: /^Hall.*already assigned/i }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    screen.getByRole("option", { name: /^Reception.*needs 2 places/i }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    screen.getByRole("option", { name: /^Cloakroom.*full/i }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    screen.getByRole("option", { name: /^Bus.*2 places left/i }),
  ).not.toHaveAttribute("aria-disabled", "true");
  await user.keyboard("{Escape}");
  expect(picker).toHaveAttribute("aria-expanded", "false");
  expect(picker).toHaveValue("");
  expect(screen.getByRole("button", { name: "Assign seva" })).toBeDisabled();
  expect(mutate).not.toHaveBeenCalled();
});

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
});

it("keeps a draft beneath its applicant row until it is cancelled and reopens with no stale values", async () => {
  setup();
  const row = screen.getByRole("row", { name: /Select Test Volunteer/ });
  fireEvent.click(
    within(row).getByRole("button", { name: "Assign seva to Test Volunteer" }),
  );
  const editor = row.nextElementSibling as HTMLElement;
  const user = userEvent.setup();
  const area = within(editor).getByRole("combobox", { name: "Seva area" });
  await user.click(
    within(editor).getByRole("button", { name: "Show seva areas" }),
  );
  const options = within(
    await screen.findByRole("listbox", { name: "Seva areas" }),
  );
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
  fireEvent.click(
    screen.getByRole("button", { name: "Assign seva to Test Volunteer" }),
  );
  expect(screen.getByRole("combobox", { name: "Seva area" })).toHaveValue("");
  expect(
    screen.queryByRole("textbox", { name: "Allocation notes (optional)" }),
  ).toBeNull();
  expect(mutate).not.toHaveBeenCalled();
});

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
    screen.getByRole("button", { name: "Assign seva to Test Guest" }),
  );
  const search = screen.getByRole<HTMLInputElement>("combobox", {
    name: "Seva area",
  });
  const save = screen.getByRole("button", { name: "Assign seva" });
  expect(search).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(save).toBeDisabled();
  await user.click(search);
  const list = within(await screen.findByRole("listbox"));
  expect(list.getByRole("option", { name: /^Bus/i })).toBeVisible();
  await user.type(search, "no such area");
  await waitFor(() => expect(list.queryAllByRole("option")).toHaveLength(0));
  expect(await screen.findByText("No matching areas.")).toBeVisible();
  expect(save).toBeDisabled();
  await user.clear(search);
  await user.type(search, "WELCOME");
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
  await user.type(search, "desk south");
  await waitFor(() => expect(list.getAllByRole("option")).toHaveLength(1));
  await user.keyboard("{ArrowDown}{Enter}");
  expect(search).toHaveAttribute("aria-expanded", "false");
  expect(search).toHaveValue("South / Welcome desk");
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
  expect(search).toHaveValue("South / Welcome desk");
  expect(save).toBeEnabled();
  expect(mutate).not.toHaveBeenCalled();
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Seva role" }),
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
});
