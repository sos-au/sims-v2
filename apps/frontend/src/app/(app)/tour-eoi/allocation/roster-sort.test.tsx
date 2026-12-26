import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { MaterialProvider } from "@/components/providers/material-provider";
import { AllocationRoster } from "./roster";
import { nextRosterSort, sortRoster } from "./roster-review";

// Small pages keep the paging test fast; a jsdom roster row is expensive.
vi.mock("@/lib/tour-eoi", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tour-eoi")>()),
  EOI_PEOPLE_PAGE_SIZE: 2,
}));
vi.mock("@/lib/tour-allocation-api", () => ({
  useChangeTourAllocation: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

type Candidate = TourAllocationWorkspace["candidates"][number];

function person(
  name: string,
  attendance: number | null,
  sevadar = true,
  age: number | null = null,
): Candidate {
  return {
    sevadar_id: sevadar ? `s-${name}` : null,
    identity_mode: sevadar ? "verified" : "guest",
    submission_id: `e-${name}`,
    source_centre_name: "Melbourne",
    source_centre_id: "mel",
    external_reference_id: null,
    display_name: `Test ${name}`,
    availability: "yes",
    unavailable_dates: [],
    attendance_12m: attendance,
    age,
    existing_seva: [],
    last_tour_seva: null,
    tour_seva_history: null,
    photo_url: null,
  };
}

const names = (people: Candidate[]) =>
  people.map((p) => p.display_name.slice("Test ".length));

describe("sortRoster", () => {
  const people = [
    person("bea", 4),
    person("Cal", null),
    person("adam", 9),
    person("Dee", 4),
    // A guest's attendance is unknown even if a number is present.
    person("Eve", 50, false),
  ];

  it("keeps the incoming order without a sort", () => {
    expect(names(sortRoster(people, null))).toEqual(names(people));
  });

  it("sorts names case-insensitively in both directions", () => {
    expect(
      names(sortRoster(people, { key: "name", direction: "asc" })),
    ).toEqual(["adam", "bea", "Cal", "Dee", "Eve"]);
    expect(
      names(sortRoster(people, { key: "name", direction: "desc" })),
    ).toEqual(["Eve", "Dee", "Cal", "bea", "adam"]);
  });

  it("keeps unknown attendance last and breaks ties by name", () => {
    expect(
      names(sortRoster(people, { key: "attendance", direction: "desc" })),
    ).toEqual(["adam", "bea", "Dee", "Cal", "Eve"]);
    expect(
      names(sortRoster(people, { key: "attendance", direction: "asc" })),
    ).toEqual(["bea", "Dee", "adam", "Cal", "Eve"]);
  });

  it("sorts by age with unknown ages last, including a guest's", () => {
    const aged = [
      person("bea", 0, true, 40),
      person("Cal", 0, true, null),
      person("adam", 0, true, 71),
      person("Dee", 0, true, 40),
      // A guest has no readable SIMS profile, so its age is unknown.
      person("Eve", 0, false, 90),
      person("Fay", 0, true, 0),
    ];
    expect(names(sortRoster(aged, { key: "age", direction: "desc" }))).toEqual([
      "adam",
      "bea",
      "Dee",
      "Fay",
      "Cal",
      "Eve",
    ]);
    expect(names(sortRoster(aged, { key: "age", direction: "asc" }))).toEqual([
      "Fay",
      "bea",
      "Dee",
      "adam",
      "Cal",
      "Eve",
    ]);
  });

  it("cycles header clicks through both directions and back to default", () => {
    let sort = nextRosterSort(null, "name");
    expect(sort).toEqual({ key: "name", direction: "asc" });
    sort = nextRosterSort(sort, "name");
    expect(sort).toEqual({ key: "name", direction: "desc" });
    expect(nextRosterSort(sort, "name")).toBeNull();
    // Attendance starts with the most active people.
    sort = nextRosterSort(sort, "attendance");
    expect(sort).toEqual({ key: "attendance", direction: "desc" });
    sort = nextRosterSort(sort, "attendance");
    expect(sort).toEqual({ key: "attendance", direction: "asc" });
    expect(nextRosterSort(sort, "attendance")).toBeNull();
    // Age starts with the oldest.
    sort = nextRosterSort(sort, "age");
    expect(sort).toEqual({ key: "age", direction: "desc" });
    sort = nextRosterSort(sort, "age");
    expect(sort).toEqual({ key: "age", direction: "asc" });
    expect(nextRosterSort(sort, "age")).toBeNull();
  });
});

function setup(
  candidates: Candidate[],
  assignments: TourAllocationWorkspace["assignments"] = [],
) {
  const data: TourAllocationWorkspace = {
    can_publish_event_seva: false,
    event_id: "event",
    can_review_availability: true,
    events: [{ id: "event", name: "Master Tour 2027", archived: false }],
    configured_sources: ["melbourne"],
    guest_feed_enabled: false,
    candidates,
    targets: [
      { id: "t-1", label: "Hall", required_count: 3, assigned_count: 0 },
    ],
    assignments,
  };
  render(
    <AllocationRoster
      data={data}
      attendanceWindow={{ period: "12m" }}
      changeAttendanceWindow={vi.fn()}
      host="melbourne"
      canPlanDemand={false}
      accessKey="test"
    />,
    { wrapper: MaterialProvider },
  );
}

// Applicants in the order the roster shows them.
const shownInOrder = () =>
  screen
    .queryAllByLabelText(/^Select Test /, {
      selector: 'input[type="checkbox"]',
    })
    .map((box) => box.getAttribute("aria-label")!.slice("Select Test ".length));

afterEach(cleanup);

const workflowBudget = { timeout: 20_000 };

// Each page holds two applicants (see the mock above).
describe("AllocationRoster sorting", () => {
  const both = {
    ...person("Bea", 4),
    availability: "partial",
    existing_seva: [
      {
        category: "Property",
        area: "Gardens",
        sub_area: "Trees",
        role: "SEVADAR",
      },
      { category: "Satsang", area: "Hall", role: "SEVADAR" },
    ],
    tour_seva_history: [{ area: "Hall", year: 2026 }],
  };
  const sunday = {
    ...person("Cal", 1),
    availability: "no",
    existing_seva: [
      { category: "Sunday Satsang", area: "Kitchen", role: "SEVADAR" },
    ],
    tour_seva_history: [{ area: "Bus", year: 2026 }],
  };
  const property = {
    ...person("Adam", 9),
    existing_seva: [
      { category: "Property", area: "Facilities", role: "SEVADAR" },
    ],
  };
  const candidates = [both, sunday, property];
  const placements = candidates.map((c, i) => ({
    id: "a-" + i,
    submission_id: c.submission_id,
    sevadar_id: c.sevadar_id,
    display_name: c.display_name,
    source_centre_name: ["Sydney", "Melbourne", "Adelaide"][i],
    target_id: "t-" + i,
    target_label: ["Tour / B / Parking", "Hall", "Tour / Z / Bus"][i],
    role: "SEVADAR" as const,
    notes: ["", "abc", "xyz"][i],
    version: 1,
    eligible: true,
  }));

  it(
    "orders the roster by the displayed sub-area, tour history, availability and allocation",
    workflowBudget,
    () => {
      setup(candidates, placements);
      const sort = (name: string) =>
        fireEvent.click(screen.getByRole("button", { name }));
      sort("Current seva");
      expect(shownInOrder()).toEqual(["Adam", "Cal"]);
      sort("Last Tour Seva");
      expect(shownInOrder()).toEqual(["Cal", "Bea"]);
      sort("Availability");
      expect(shownInOrder()).toEqual(["Adam", "Bea"]);
      sort("Availability");
      expect(shownInOrder()).toEqual(["Cal", "Bea"]);
      sort("Tour allocation");
      expect(shownInOrder()).toEqual(["Adam", "Cal"]);
      expect(screen.getByLabelText("Sort", { selector: "select" })).toHaveValue(
        "allocation:asc",
      );
    },
  );

  it(
    "matches Pool only for no recorded current seva, even with a tour allocation",
    workflowBudget,
    () => {
      setup(
        [
          { ...both, existing_seva: [] },
          { ...sunday, existing_seva: null },
          property,
          person("Guest", null, false),
        ],
        placements,
      );
      const choosePool = () => {
        const menu = screen.getByRole("combobox", {
          name: "Current seva type",
        });
        const option = within(menu).getByRole<HTMLOptionElement>("option", {
          name: "Pool",
        });
        fireEvent.change(menu, { target: { value: option.value } });
      };
      fireEvent.click(screen.getByRole("button", { name: /More filters/ }));
      choosePool();
      expect(shownInOrder()).toEqual(["Bea"]);
      fireEvent.click(screen.getByRole("button", { name: /Fewer filters/ }));
      fireEvent.click(
        screen.getByRole("button", { name: "Remove filter: Pool" }),
      );
      expect(shownInOrder()).toEqual(["Bea", "Cal"]);
      fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
      choosePool();
      const saved = within(
        screen.getByRole("table", { name: "Saved allocations" }),
      );
      expect(
        saved.getAllByText(/^Test /).map((node) => node.textContent),
      ).toEqual(["Test Bea"]);
    },
  );

  it(
    "matches both categories for a dual sevadar and combines with saved allocation sorting",
    workflowBudget,
    () => {
      setup([...candidates, person("Guest", null, false)], placements);
      const choose = (value: string) =>
        fireEvent.change(
          screen.getByLabelText("Current seva type", { selector: "select" }),
          { target: { value } },
        );
      fireEvent.click(screen.getByRole("button", { name: /More filters/ }));
      choose("Sunday");
      expect(shownInOrder()).toEqual(["Bea", "Cal"]);
      expect(screen.queryByRole("button", { name: /Next/ })).toBeNull();
      choose("Property");
      expect(shownInOrder()).toEqual(["Bea", "Adam"]);
      fireEvent.click(screen.getByRole("tab", { name: /^Allocations/ }));
      const saved = within(
        screen.getByRole("table", { name: "Saved allocations" }),
      );
      const shown = () =>
        saved.getAllByText(/^Test /).map((node) => node.textContent);
      const sort = (name: string) =>
        fireEvent.click(saved.getByRole("button", { name }));
      sort("Seva area");
      expect(shown()).toEqual(["Test Adam", "Test Cal"]);
      sort("Seva area");
      expect(shown()).toEqual(["Test Bea", "Test Cal"]);
      choose("Sunday");
      sort("Source centre");
      expect(shown()).toEqual(["Test Cal", "Test Bea"]);
      choose("Property");
      expect(shown()).toEqual(["Test Adam", "Test Bea"]);
      fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
      sort("Notes");
      expect(shown()).toEqual(["Test Cal", "Test Adam"]);
      sort("Applicant");
      expect(shown()).toEqual(["Test Adam", "Test Bea"]);
      expect(
        saved.getByRole("columnheader", { name: "Applicant" }),
      ).toHaveAttribute("aria-sort", "ascending");
    },
  );

  it(
    "sorts from the column headers and reports the order to assistive technology",
    workflowBudget,
    () => {
      setup([person("Bea", 4), person("Cal", null), person("Adam", 9)]);
      expect(shownInOrder()).toEqual(["Bea", "Cal"]);
      const header = (name: RegExp) =>
        screen.getByRole("columnheader", { name });

      fireEvent.click(screen.getByRole("button", { name: /^Applicant/ }));
      expect(shownInOrder()).toEqual(["Adam", "Bea"]);
      expect(header(/^Applicant/)).toHaveAttribute("aria-sort", "ascending");

      fireEvent.click(screen.getByRole("button", { name: /^Applicant/ }));
      expect(shownInOrder()).toEqual(["Cal", "Bea"]);
      expect(header(/^Applicant/)).toHaveAttribute("aria-sort", "descending");

      fireEvent.click(screen.getByRole("button", { name: /^Attendance/ }));
      expect(shownInOrder()).toEqual(["Adam", "Bea"]);
      expect(header(/^Attendance/)).toHaveAttribute("aria-sort", "descending");
      expect(header(/^Applicant/)).not.toHaveAttribute("aria-sort");

      fireEvent.click(screen.getByRole("button", { name: /^Attendance/ }));
      expect(shownInOrder()).toEqual(["Bea", "Adam"]);

      fireEvent.click(screen.getByRole("button", { name: /^Attendance/ }));
      expect(shownInOrder()).toEqual(["Bea", "Cal"]);
      expect(header(/^Attendance/)).not.toHaveAttribute("aria-sort");
    },
  );

  it(
    "shows age in its own column and sorts by it from the header or Sort menu",
    workflowBudget,
    () => {
      setup([
        person("Bea", 4, true, 30),
        person("Cal", 1, false, 99),
        person("Adam", 9, true, 62),
      ]);
      const ageCell = (name: string) =>
        screen
          .getByLabelText(`Select Test ${name}`, { selector: "input" })
          .closest("tr")!
          .querySelector('td[data-roster-column="age"]')!;
      expect(ageCell("Bea")).toHaveTextContent("30");
      // Unlinked applicants never expose an age, even if one is sent.
      expect(ageCell("Cal")).toHaveTextContent("Unknown");
      expect(screen.getByRole("columnheader", { name: "Age" })).toHaveAttribute(
        "title",
        "Approximate: the age reached this calendar year",
      );

      fireEvent.click(screen.getByRole("button", { name: /^Age/ }));
      expect(shownInOrder()).toEqual(["Adam", "Bea"]);
      expect(screen.getByRole("columnheader", { name: "Age" })).toHaveAttribute(
        "aria-sort",
        "descending",
      );
      fireEvent.click(screen.getByRole("button", { name: /^Age/ }));
      expect(shownInOrder()).toEqual(["Bea", "Adam"]);

      const sortMenu = screen.getByLabelText("Sort", { selector: "select" });
      expect(sortMenu).toHaveValue("age:asc");
      expect(
        within(sortMenu).getByRole("option", { name: "Age (oldest first)" }),
      ).toBeInTheDocument();
      fireEvent.change(sortMenu, { target: { value: "age:desc" } });
      expect(shownInOrder()).toEqual(["Adam", "Bea"]);
    },
  );

  it(
    "sorts the whole roster before paging and returns to the first page",
    workflowBudget,
    () => {
      setup([person("Bea", 4), person("Cal", 1), person("Adam", 9)]);
      expect(shownInOrder()).toEqual(["Bea", "Cal"]);
      fireEvent.click(screen.getByRole("button", { name: /Next/ }));
      expect(shownInOrder()).toEqual(["Adam"]);

      fireEvent.change(screen.getByLabelText("Sort", { selector: "select" }), {
        target: { value: "name:desc" },
      });
      // Back on page 1, which starts the order across the whole roster.
      expect(shownInOrder()).toEqual(["Cal", "Bea"]);
      fireEvent.click(screen.getByRole("button", { name: /Next/ }));
      expect(shownInOrder()).toEqual(["Adam"]);

      fireEvent.change(screen.getByLabelText("Sort", { selector: "select" }), {
        target: { value: "attendance:asc" },
      });
      expect(shownInOrder()).toEqual(["Cal", "Bea"]);
    },
  );
});
