import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import AttendanceImportPage from "./page";

let perms = new Set<string>(["attendance.read"]);
let databaseCentre: string | null = "c-db";
let people = { items: [] as unknown[], total: 0, truncated: false };
let table = { items: [] as unknown[], total: 0, truncated: false };
let opened: unknown = null;
let records: unknown[] = [];
let summary: unknown = undefined;
const matchMutate = vi.fn();
const previewMutate = vi.fn();
const peopleViews: string[] = [];
const peopleDates: unknown[] = [];
const contactReads: string[] = [];

// The top-bar centre is another centre; the page must never read it.
vi.mock("@/components/centre-context", () => ({
  useCentre: () => {
    throw new Error("The import page must not read the top-bar centre");
  },
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    user: { database_centre_id: databaseCentre },
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[], centre: string | null) =>
      centre === "c-db" && [p].flat().some((x) => perms.has(x)),
  }),
}));

const { idle } = vi.hoisted(() => ({
  idle: () => ({ mutate: () => undefined, isPending: false }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useImportSummary: () => ({ data: summary, isLoading: false }),
  useImportPeople: (view: string, _offset: number, dates: unknown = {}) => {
    peopleViews.push(view);
    peopleDates.push(dates);
    return { data: people, isLoading: false, isError: false };
  },
  useImportPerson: (key: string | null) => {
    contactReads.push("person");
    return {
      data: key ? opened : undefined,
      isLoading: false,
      isError: false,
    };
  },
  useImportPeopleTable: () => ({ data: table, isLoading: false }),
  useImportBatches: () => ({ data: [] }),
  useImportActions: () => ({ data: [], isLoading: false }),
  useUndoImportAction: idle,
  useCreateAttendanceImport: idle,
  useRunMatching: idle,
  useMatchPerson: () => ({ mutate: matchMutate, isPending: false }),
  useDeleteRecords: idle,
  useTagRecords: idle,
  useUndoRecords: idle,
  useRestoreRecords: idle,
  useBulkAssign: idle,
  useBulkDelete: idle,
  useBulkTag: idle,
  useAcceptClearPreview: () => ({ mutate: previewMutate, isPending: false }),
  useApplyAcceptClear: idle,
  useSevadarSearch: () => {
    contactReads.push("search");
    return { data: undefined, isFetching: false };
  },
  useImportRecords: () => ({
    data: records,
    isLoading: false,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    fetchNextPage: vi.fn(),
  }),
  IMPORT_PEOPLE_PAGE_SIZE: 50,
  PEOPLE_TABLE_PAGE_SIZE: 25,
  SEVADAR_SEARCH_MIN_CHARS: 2,
}));

function person(key: string, first: string, tagged = 0) {
  return {
    person_key: key,
    first_name: first,
    last_name: "Kumar",
    mobile: "0412 345 678",
    email: null,
    corrected: {},
    visitor_statuses: ["SEVADAR"],
    company_names: [],
    row_count: 1,
    tagged_count: tagged,
    warning_count: 0,
    first_event_time: "2022-03-04T22:04:00",
    last_event_time: "2022-03-04T22:04:00",
    rows: [{ record_id: `${key}-r`, row_version: 1 }],
    candidates: [
      {
        target_id: "s-1",
        human_ref: "SVD-MEL-000001",
        display_name: "Rajesh Kumar",
        status: "Active",
        mobile: null,
        email: null,
        signals: ["mobile_exact"],
      },
    ],
    earlier_matches: [],
    clear: true,
    bulk_acceptable: true,
  };
}

function tableRow(key: string, first: string) {
  return {
    person_key: key,
    first_name: first,
    last_name: "Kumar",
    mobile: "0412 345 678",
    email: null,
    corrected: {},
    row_count: 1,
    first_event_time: "2022-03-04T22:04:00",
    last_event_time: "2022-03-04T22:04:00",
    review_count: 1,
    contractor_count: 0,
    matched: [],
    already_count: 0,
    deleted_count: 0,
    invalid_count: 0,
    rows: [{ record_id: `${key}-r`, row_version: 1 }],
    top_candidate: null,
  };
}

const SUMMARY = {
  centre_name: "Example Centre",
  review_people: 1,
  review_rows: 1,
  contractor_people: 1,
  contractor_rows: 2,
  matched_rows: 0,
  already_recorded_rows: 0,
  deleted_rows: 0,
  invalid_rows: 0,
  bulk_people: 0,
  bulk_rows: 0,
  truncated: false,
  total_rows: 3,
  batch_count: 1,
  people: 2,
  matched_profiles: 0,
};

afterEach(() => {
  cleanup();
  databaseCentre = "c-db";
  perms = new Set(["attendance.read"]);
  people = { items: [], total: 0, truncated: false };
  table = { items: [], total: 0, truncated: false };
  opened = null;
  records = [];
  summary = undefined;
  peopleViews.length = 0;
  peopleDates.length = 0;
  contactReads.length = 0;
  matchMutate.mockReset();
  previewMutate.mockReset();
});

describe("Attendance Import page", () => {
  it("refuses a user without attendance_import.read and says who can help", () => {
    render(<AttendanceImportPage />);
    expect(
      screen.getByText(
        "You cannot open Attendance Import because your role does not include the attendance import queue. Ask a national administrator if you need it.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload file" })).toBeNull();
  });

  it("shows the empty queue in plain words", () => {
    perms = new Set(["attendance_import.read", "attendance_import.delete"]);
    render(<AttendanceImportPage />);
    expect(
      screen.getByRole("heading", { name: "Attendance Import" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Nothing to review. All uploaded check-ins are matched, already in SIMS or deleted.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Check for new matches" }),
    ).toBeNull();
  });
});

describe("database centre", () => {
  it("opens for a reader whose permission is on the database centre only", () => {
    perms = new Set(["attendance_import.read"]);
    summary = { ...SUMMARY, centre_name: "Home Centre" };
    render(<AttendanceImportPage />);
    expect(screen.getByText("Home Centre")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Check-ins: 3 from 1 file" }),
    ).toBeInTheDocument();
  });

  it("shows the centre only once the summary names it", () => {
    perms = new Set(["attendance_import.read"]);
    const { rerender } = render(<AttendanceImportPage />);
    expect(screen.queryByText("Centre")).toBeNull();

    summary = { ...SUMMARY, centre_name: "" };
    rerender(<AttendanceImportPage />);
    expect(screen.queryByText("Centre")).toBeNull();

    summary = { ...SUMMARY, centre_name: "Home Centre" };
    rerender(<AttendanceImportPage />);
    expect(screen.getByText("Centre")).toBeInTheDocument();
    expect(screen.getByText("Home Centre")).toBeInTheDocument();
  });

  it("says so when the database has no home centre", () => {
    perms = new Set(["attendance_import.read"]);
    databaseCentre = null;
    render(<AttendanceImportPage />);
    expect(
      screen.getByText(
        "Attendance import is not available: this database's centre is not set. Ask the system administrator to set it.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload file" })).toBeNull();
  });
});

function countsStrip() {
  return within(
    screen.getByRole("region", { name: "Check-ins in this centre" }),
  );
}

function chosen(label: string) {
  return (screen.getByLabelText(label) as HTMLSelectElement).value;
}

function listFrom() {
  return within(
    screen.getByRole("search", { name: "Filter people" }),
  ).getByLabelText("From") as HTMLInputElement;
}

describe("read-only view", () => {
  it("Show lists likely contractors only; Hide hides them; the other filters stay", async () => {
    perms = new Set(["attendance_import.read"]);
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    await userEvent.selectOptions(screen.getByLabelText("Status"), "matched");
    fireEvent.change(listFrom(), { target: { value: "2026-12-14" } });
    await userEvent.click(countsStrip().getByRole("button", { name: "Show" }));
    expect(chosen("Likely contractor")).toBe("only");
    expect(chosen("Status")).toBe("matched");
    expect(listFrom().value).toBe("2026-12-14");
    expect(
      countsStrip().getByRole("button", {
        name: "Likely contractor: 2 check-ins (shown)",
      }),
    ).toBeInTheDocument();
    await userEvent.click(countsStrip().getByRole("button", { name: "Hide" }));
    expect(chosen("Likely contractor")).toBe("hide");
    expect(chosen("Status")).toBe("matched");
    expect(listFrom().value).toBe("2026-12-14");
    expect(
      countsStrip().getByRole("button", { name: "Show" }),
    ).toBeInTheDocument();
  });

  it("the strip button follows the Likely contractor filter", async () => {
    perms = new Set(["attendance_import.read"]);
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    const filter = screen.getByLabelText("Likely contractor");
    await userEvent.selectOptions(filter, "only");
    expect(
      countsStrip().getByRole("button", { name: "Hide" }),
    ).toBeInTheDocument();
    await userEvent.selectOptions(filter, "all");
    expect(
      countsStrip().getByRole("button", { name: "Show" }),
    ).toBeInTheDocument();
  });

  it("shows the summary and the people table, never the guided card", () => {
    perms = new Set(["attendance_import.read"]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    table = { items: [tableRow("pk-1", "Rajes")], total: 1, truncated: false };
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    expect(
      screen.getByRole("button", { name: "Check-ins: 3 from 1 file" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Rajes Kumar · 0412 345 678 · 1 check-in, 05 Mar 2022"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Who is this?" })).toBeNull();
    for (const name of [
      "Skip for now",
      "Upload file",
      "List view",
      "Recent actions",
      "Check for new matches",
    ]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    // Both reads show sevadar mobiles and emails, and refuse read-only users.
    expect(peopleViews).toEqual([]);
    expect(contactReads).toEqual([]);
  });
});

describe("operator views", () => {
  it("puts the secondary controls above the main area in both views", async () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    render(<AttendanceImportPage />);
    const before = (a: Element, b: Element) =>
      (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    const listButton = screen.getByRole("button", { name: "List view" });
    expect(
      before(listButton, screen.getByRole("heading", { name: "Who is this?" })),
    ).toBe(true);
    await userEvent.click(listButton);
    expect(
      before(
        screen.getByRole("button", { name: "Guided view" }),
        screen.getByRole("region", { name: "People" }),
      ),
    ).toBe(true);
  });

  it("starts on the guided card; List view opens the people table", async () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    render(<AttendanceImportPage />);
    expect(
      screen.getByRole("heading", { name: "Who is this?" }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "List view" }));
    expect(screen.queryByRole("heading", { name: "Who is this?" })).toBeNull();
    expect(
      screen.getByText("No people match these filters."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Guided view" }));
    expect(
      screen.getByRole("heading", { name: "Who is this?" }),
    ).toBeInTheDocument();
  });

  it("Show runs the guided view over likely contractors", async () => {
    perms = new Set([
      "attendance_import.read",
      "attendance_import.match",
      "attendance_import.delete",
    ]);
    people = { items: [person("pk-1", "Tom", 1)], total: 1, truncated: false };
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    await userEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(peopleViews).toContain("contractor");
    expect(screen.getByText("Showing likely contractors.")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Not a contractor: move to review" }),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Back to review" }),
    );
    expect(screen.queryByText("Showing likely contractors.")).toBeNull();
  });

  it("Hide in the counts strip goes back to the review list", async () => {
    perms = new Set([
      "attendance_import.read",
      "attendance_import.match",
      "attendance_import.delete",
    ]);
    people = { items: [person("pk-1", "Tom", 1)], total: 1, truncated: false };
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    await userEvent.click(countsStrip().getByRole("button", { name: "Show" }));
    expect(screen.getByText("Showing likely contractors.")).toBeInTheDocument();
    await userEvent.click(countsStrip().getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("Showing likely contractors.")).toBeNull();
    expect(
      countsStrip().getByRole("button", {
        name: "Likely contractor: 2 check-ins (hidden)",
      }),
    ).toBeInTheDocument();
    expect(
      countsStrip().getByRole("button", { name: "Show" }),
    ).toBeInTheDocument();
  });

  it("in the list view, Show and Hide change only the Likely contractor filter", async () => {
    perms = new Set([
      "attendance_import.read",
      "attendance_import.match",
      "attendance_import.delete",
    ]);
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    await userEvent.click(screen.getByRole("button", { name: "List view" }));
    await userEvent.selectOptions(screen.getByLabelText("Status"), "matched");
    fireEvent.change(listFrom(), { target: { value: "2026-12-14" } });
    await userEvent.click(countsStrip().getByRole("button", { name: "Show" }));
    expect(chosen("Likely contractor")).toBe("only");
    expect(chosen("Status")).toBe("matched");
    expect(listFrom().value).toBe("2026-12-14");
    expect(
      countsStrip().getByRole("button", {
        name: "Likely contractor: 2 check-ins (shown)",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Showing likely contractors.")).toBeNull();
    expect(
      screen.getByRole("button", { name: "Guided view" }),
    ).toBeInTheDocument();
    await userEvent.click(countsStrip().getByRole("button", { name: "Hide" }));
    expect(chosen("Likely contractor")).toBe("hide");
    expect(chosen("Status")).toBe("matched");
    expect(listFrom().value).toBe("2026-12-14");
    expect(
      screen.getByRole("button", { name: "Guided view" }),
    ).toBeInTheDocument();
  });

  it("keeps the list view's Show apart from the guided view", async () => {
    perms = new Set([
      "attendance_import.read",
      "attendance_import.match",
      "attendance_import.delete",
    ]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    await userEvent.click(screen.getByRole("button", { name: "List view" }));
    await userEvent.click(countsStrip().getByRole("button", { name: "Show" }));
    await userEvent.click(screen.getByRole("button", { name: "Guided view" }));
    expect(
      countsStrip().getByRole("button", {
        name: "Likely contractor: 2 check-ins (hidden)",
      }),
    ).toBeInTheDocument();
    expect(
      countsStrip().getByRole("button", { name: "Show" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Showing likely contractors.")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "List view" }));
    expect(chosen("Likely contractor")).toBe("only");
  });

  it("Open puts the chosen person first in the guided view", async () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    table = { items: [tableRow("pk-2", "Meena")], total: 1, truncated: false };
    opened = person("pk-2", "Meena");
    records = [
      {
        id: "pk-2-r",
        row_version: 1,
        state: "SUGGESTIONS_READY",
        person_key: "pk-2",
        event_time: "2022-03-04T22:04:00",
        event_end_time: null,
        likely_contractor: false,
        matched_sevadar: null,
        delete_reason: null,
        validation_warnings: [],
      },
    ];
    render(<AttendanceImportPage />);
    await userEvent.click(screen.getByRole("button", { name: "List view" }));
    await userEvent.click(screen.getByRole("button", { name: /^Meena Kumar/ }));
    await userEvent.click(
      screen.getByRole("button", { name: /^Open check-in/ }),
    );
    expect(
      screen.getByRole("heading", { name: "Who is this?" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Meena")).toBeInTheDocument();
    expect(screen.queryByText("Rajes")).toBeNull();
  });
});

const OPERATOR = ["attendance_import.read", "attendance_import.match"];

function guidedDates() {
  return within(
    screen.getByRole("search", { name: "Filter people by check-in date" }),
  );
}

function setGuidedDates(from: string, to: string) {
  fireEvent.change(guidedDates().getByLabelText("From"), {
    target: { value: from },
  });
  fireEvent.change(guidedDates().getByLabelText("To"), {
    target: { value: to },
  });
}

describe("guided check-in dates", () => {
  it("asks for the people with a check-in in the period, as Melbourne days in UTC", () => {
    perms = new Set(OPERATOR);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    render(<AttendanceImportPage />);
    expect(
      guidedDates().getByRole("group", { name: "Check-in dates" }),
    ).toBeInTheDocument();
    expect(peopleDates[0]).toEqual({});
    setGuidedDates("2026-12-14", "2026-12-20");
    expect(peopleDates[peopleDates.length - 1]).toEqual({
      event_from: "2026-12-13T13:00:00",
      event_to: "2026-12-20T12:59:59",
    });
  });

  it("says so when no one has a check-in in the dates", () => {
    perms = new Set(OPERATOR);
    render(<AttendanceImportPage />);
    setGuidedDates("2027-01-01", "2027-01-07");
    expect(
      screen.getByText(
        "No one in this list has a check-in in these dates. Change or clear the dates to see other people.",
      ),
    ).toBeInTheDocument();
  });

  it("starts again from the first person when the dates change", async () => {
    perms = new Set(OPERATOR);
    people = {
      items: [person("pk-1", "Rajes"), person("pk-2", "Meena")],
      total: 2,
      truncated: false,
    };
    render(<AttendanceImportPage />);
    await userEvent.click(screen.getByRole("button", { name: "Skip for now" }));
    expect(screen.getByText("Person 2 of 2")).toBeInTheDocument();
    setGuidedDates("2026-12-14", "2026-12-20");
    expect(screen.getByText("Person 1 of 2")).toBeInTheDocument();
  });

  it("keeps the dates for likely contractors, apart from the list view's dates", async () => {
    perms = new Set([...OPERATOR, "attendance_import.delete"]);
    people = { items: [person("pk-1", "Tom", 1)], total: 1, truncated: false };
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    setGuidedDates("2026-12-14", "2026-12-20");
    await userEvent.click(countsStrip().getByRole("button", { name: "Show" }));
    expect(peopleViews[peopleViews.length - 1]).toBe("contractor");
    expect(peopleDates[peopleDates.length - 1]).toEqual({
      event_from: "2026-12-13T13:00:00",
      event_to: "2026-12-20T12:59:59",
    });
    expect(
      (guidedDates().getByLabelText("From") as HTMLInputElement).value,
    ).toBe("2026-12-14");
    await userEvent.click(screen.getByRole("button", { name: "List view" }));
    const sheet = within(screen.getByRole("search", { name: "Filter people" }));
    expect((sheet.getByLabelText("From") as HTMLInputElement).value).toBe("");
  });

  it("keeps focus in the date box after a change of view", async () => {
    perms = new Set([...OPERATOR, "attendance_import.delete"]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    summary = SUMMARY;
    render(<AttendanceImportPage />);
    await userEvent.click(countsStrip().getByRole("button", { name: "Show" }));
    await userEvent.click(
      screen.getByRole("button", { name: "Back to review" }),
    );
    const from = guidedDates().getByLabelText("From");
    from.focus();
    fireEvent.change(from, { target: { value: "2026-12-14" } });
    expect(guidedDates().getByLabelText("From")).toHaveFocus();
  });
});

describe("focus after the card changes", () => {
  it("moves focus to the next person's question after Skip", async () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    people = {
      items: [person("pk-1", "Rajes"), person("pk-2", "Asha")],
      total: 2,
      truncated: false,
    };
    render(<AttendanceImportPage />);
    await userEvent.click(screen.getByRole("button", { name: "Skip for now" }));
    expect(screen.getByText("Person 2 of 2")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Who is this?" })).toHaveFocus();
  });

  it("moves focus to the empty-queue message when the last person leaves", async () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    matchMutate.mockImplementation((_body, options) =>
      options.onSuccess({ action_id: "a-1", matched: 1, skipped: [] }),
    );
    const { rerender } = render(<AttendanceImportPage />);
    await userEvent.click(
      screen.getByRole("button", {
        name: "Match this check-in to Rajesh Kumar",
      }),
    );
    people = { items: [], total: 0, truncated: false };
    rerender(<AttendanceImportPage />);
    expect(
      screen.getByText(
        "Nothing to review. All uploaded check-ins are matched, already in SIMS or deleted.",
      ),
    ).toHaveFocus();
  });
});

describe("Accept clear matches panel", () => {
  it("opens below the whole row of secondary buttons", async () => {
    perms = new Set([
      "attendance_import.read",
      "attendance_import.match",
      "attendance_import.bulk",
    ]);
    summary = { ...SUMMARY, bulk_people: 1, bulk_rows: 1 };
    people = { items: [person("pk-1", "Rajes")], total: 1, truncated: false };
    previewMutate.mockImplementation((_body, options) =>
      options.onSuccess([
        {
          person_key: "pk-1",
          target_id: "s-1",
          human_ref: "SVD-MEL-000001",
          display_name: "Rajesh Kumar",
          first_name: "Rajes",
          last_name: "Kumar",
          mobile: "0412 345 678",
          signals: [],
          rows: [{ record_id: "pk-1-r", row_version: 1 }],
        },
      ]),
    );
    render(<AttendanceImportPage />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (1 person)" }),
    );
    const panel = screen
      .getByRole("heading", { name: "Accept clear matches" })
      .closest("section")!;
    const row = screen.getByRole("button", {
      name: "List view",
    }).parentElement!;
    const last = row.lastElementChild!;
    expect(row.contains(panel)).toBe(false);
    expect(
      last.compareDocumentPosition(panel) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });
});
