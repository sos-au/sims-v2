import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
  });
});

function setup(candidates: Candidate[]) {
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
    assignments: [],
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
