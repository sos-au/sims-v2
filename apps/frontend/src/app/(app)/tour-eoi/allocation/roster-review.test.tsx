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
    area: "Hall",
    event: "Winter Tour",
    year: 2024,
    role: "SEVADAR",
  },
  photo_url: "/api/v1/files/synthetic-thumbnail?variant=thumbnail",
};
function setup(
  prepare?: (data: TourAllocationWorkspace) => void,
  host: TourHost = "melbourne",
) {
  const data: TourAllocationWorkspace = {
    event_id: "event",
    events: [{ id: "event", name: "Master Tour", archived: false }],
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

        notes: "",
        version: 1,
        eligible: true,
      },
    ],
  };
  prepare?.(data);
  render(<AllocationRoster data={data} host={host} canPlanDemand={false} />);
}
beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);
const attendanceLabel = "Attendance (last 12 months)";
const changeFilter = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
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
    changeFilter("Source centre", sources[0]);
    expect(
      screen.getByText(
        /No eligible EOIs from .* are in the synced roster.*EOI feed details/,
      ),
    ).toBeVisible();
    expect(screen.queryByLabelText("Select all matching EOIs")).toBeNull();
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
  expect(screen.getByRole("heading", { name: "Placements (1)" })).toBeVisible();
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
  expect(screen.getByText("Prior applicant")).toBeVisible();
});
it("shows saved placement counts instead of unknown eligibility for archived events", () => {
  setup((data) => {
    data.events[0].archived = true;
    data.candidates = [];
    data.assignments[0].source_location_slug = "adelaide";
  });
  const menu = within(screen.getByLabelText("Source centre"));
  expect(
    menu.getByRole("option", { name: "Adelaide (1 placement)" }),
  ).toBeInTheDocument();
  expect(
    menu.getByRole("option", { name: "Melbourne (0 placements)" }),
  ).toBeInTheDocument();
  changeFilter("Source centre", "adelaide");
  expect(screen.getByRole("heading", { name: "Placements (1)" })).toBeVisible();
});
function attendanceRoster() {
  setup((data) => {
    for (const [name, count] of [
      ["Zero", 0],
      ["One", 1],
      ["Unknown", null],
      ["Interstate", 8],
    ] as const) {
      const interstate = name === "Interstate";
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
it("shows matched history without expanding, falls back to initials if the photo fails and combines roster filters", () => {
  setup();
  const row = screen.getByRole("row", { name: /Select Test Volunteer/ });
  expect(within(row).getByRole("cell", { name: /8 days$/ })).toBeVisible();
  expect(within(row).getByText("Satsang → Kitchen")).toBeVisible();
  expect(within(row).getByText("Winter Tour · 2024")).toBeVisible();
  const photo = within(row).getByRole("img", { name: "Test Volunteer" });
  expect((photo as HTMLImageElement).src).toBe(
    new URL(sample.photo_url, window.location.href).href,
  );
  fireEvent.error(photo);
  expect(within(row).getByText("TV")).toBeVisible();
  const choose = (label: string, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  choose("Current seva", "area:Kitchen");
  choose("Last Master Tour seva", "area:Hall");
  choose("Placement status", "assigned");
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
  choose("Current seva", "unmatched");
  expect(
    screen.getByRole("checkbox", { name: "Select Test Guest" }),
  ).toBeVisible();
  expect(mutate).not.toHaveBeenCalled();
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
    if (count) changeFilter("Attendance count", count);
    expect(shownApplicants()).toEqual(names);
  },
);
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
    name: "Select all matching EOIs",
  });
  fireEvent.click(selectAll);
  expect(
    table.getByRole("checkbox", { name: "Select Test One" }),
  ).toBeChecked();
  expect(
    table.getByRole("checkbox", { name: "Select Test Volunteer" }),
  ).toBeChecked();
  expect(
    screen.getByRole("heading", { name: "Assign seva to 2 selected" }),
  ).toBeVisible();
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
  expect(screen.getByLabelText("Select Test Guest")).not.toBeChecked();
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
  fireEvent.click(screen.getByLabelText("Select all matching EOIs"));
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

it("offers a single roster table without a layout switcher and clears hidden selections after a centre change", () => {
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
  expect(
    screen.queryByRole("heading", { name: /Assign seva to .*selected/ }),
  ).toBeNull();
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
  await user.click(area);
  await user.click(await screen.findByRole("option", { name: /^Bus/i }));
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
  await user.click(save);
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith({
      action: "create",
      body: { submission_id: "e-2", target_id: "33", notes: "" },
    }),
  );
  expect(mutate).toHaveBeenCalledTimes(1);
});
