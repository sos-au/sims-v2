import * as React from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PersonSummary } from "@/lib/attendance-intake-api";
import { setDisplayTimeZone } from "@/lib/utils";
import { DEFAULT_TABLE_FILTERS, type TableFilters } from "./people-filters";
import { PeopleTable } from "./people-table";

const READ = "attendance_import.read";
const MATCH = "attendance_import.match";
const DELETE = "attendance_import.delete";
const BULK = "attendance_import.bulk";

let perms = new Set<string>([READ]);
let people: PersonSummary[] = [];
let total = 0;
let records: Array<Record<string, unknown>> = [];
const tableCalls: Array<[Record<string, unknown>, number]> = [];
const undoMutate = vi.fn();
const restoreMutate = vi.fn();
const assignMutate = vi.fn();
const bulkDeleteMutate = vi.fn();
const tagMutate = vi.fn();

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    user: { database_centre_id: "c-db" },
    isLoading: false,
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  PEOPLE_TABLE_PAGE_SIZE: 25,
  SEVADAR_SEARCH_MIN_CHARS: 2,
  useImportPeopleTable: (filters: Record<string, unknown>, page: number) => {
    tableCalls.push([filters, page]);
    return {
      data: { items: people, total, truncated: false },
      isLoading: false,
      isError: false,
    };
  },
  useImportBatches: () => ({
    data: [
      {
        id: "b-1",
        source_revision: "legacy-march.csv 2026-11-16 00:20:13Z abcd1234",
        submitted_at: "2026-11-16T00:20:13",
      },
    ],
  }),
  useImportRecords: () => ({
    data: records,
    isLoading: false,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    fetchNextPage: vi.fn(),
  }),
  useUndoRecords: () => ({ mutate: undoMutate, isPending: false }),
  useRestoreRecords: () => ({ mutate: restoreMutate, isPending: false }),
  useBulkAssign: () => ({ mutate: assignMutate, isPending: false }),
  useBulkDelete: () => ({ mutate: bulkDeleteMutate, isPending: false }),
  useDeleteRecords: () => ({ mutate: vi.fn(), isPending: false }),
  useBulkTag: () => ({ mutate: tagMutate, isPending: false }),
  useSevadarSearch: (q: string) => ({
    data:
      q.length >= 2
        ? {
            more: false,
            items: [
              {
                target_id: "s-1",
                human_ref: "SVD-MEL-000001",
                display_name: "Rajesh Kumar",
                status: "Active",
                mobile: null,
                email: null,
                signals: [],
              },
            ],
          }
        : undefined,
    isFetching: false,
    isError: false,
  }),
}));

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));

afterEach(() => {
  cleanup();
  setDisplayTimeZone(null);
  perms = new Set([READ]);
  people = [];
  total = 0;
  records = [];
  tableCalls.length = 0;
  for (const mock of [
    undoMutate,
    restoreMutate,
    assignMutate,
    bulkDeleteMutate,
    tagMutate,
  ]) {
    mock.mockReset();
  }
});

function refs(prefix: string, count: number) {
  return Array.from({ length: count }, (_, n) => ({
    record_id: `${prefix}-${n + 1}`,
    row_version: n + 2,
  }));
}

function raj(): PersonSummary {
  return {
    person_key: "pk-raj",
    first_name: "Raj",
    last_name: "Kumar",
    mobile: "0412 345 679",
    email: null,
    corrected: {},
    row_count: 47,
    first_event_time: "2022-03-05T01:00:00",
    last_event_time: "2024-06-18T01:00:00",
    review_count: 5,
    contractor_count: 0,
    matched: [
      {
        target_id: "s-1",
        human_ref: "SVD-MEL-000123",
        display_name: "Rajesh Kumar",
        count: 40,
      },
    ],
    already_count: 2,
    deleted_count: 0,
    invalid_count: 0,
    rows: refs("raj", 47),
    top_candidate: { target_id: "s-1", display_name: "Rajesh Kumar" },
  };
}

function asha(overrides: Partial<PersonSummary> = {}): PersonSummary {
  return {
    person_key: "pk-asha",
    first_name: "Asha",
    last_name: "Singh",
    mobile: null,
    email: null,
    corrected: {},
    row_count: 1,
    first_event_time: "2022-03-05T01:00:00",
    last_event_time: "2022-03-05T01:00:00",
    review_count: 1,
    contractor_count: 0,
    matched: [],
    already_count: 0,
    deleted_count: 0,
    invalid_count: 0,
    rows: refs("asha", 1),
    top_candidate: { target_id: "s-2", display_name: "Asha Singh" },
    ...overrides,
  };
}

function record(id: string, version: number, state: string, day: number) {
  return {
    id,
    row_version: version,
    state,
    person_key: "pk-raj",
    event_time: new Date(Date.UTC(2022, 2, day, 1, 4))
      .toISOString()
      .slice(0, 19),
    event_end_time: null,
    likely_contractor: false,
    matched_sevadar:
      state === "PUBLISHED"
        ? { id: "s-1", display_name: "Rajesh Kumar", status: "Active" }
        : null,
    delete_reason: state === "REJECTED" ? "VISITOR" : null,
    validation_warnings: [],
  };
}

function Harness({ onOpen = vi.fn() }: { onOpen?: (key: string) => void }) {
  const [filters, setFilters] = React.useState<TableFilters>(
    DEFAULT_TABLE_FILTERS,
  );
  return (
    <PeopleTable
      filters={filters}
      onFiltersChange={setFilters}
      onActed={vi.fn()}
      onOpen={onOpen}
    />
  );
}

function lastFilters() {
  return tableCalls[tableCalls.length - 1][0];
}

async function openRaj() {
  await userEvent.click(screen.getByRole("button", { name: /^Raj Kumar/ }));
}

describe("PeopleTable rows", () => {
  it("shows a person in the owner's two lines", () => {
    people = [raj()];
    total = 1;
    render(<Harness />);
    expect(
      screen.getByText(
        "Raj Kumar · 0412 345 679 · 47 check-ins, 05 Mar 2022 to 18 Jun 2024",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "40 matched to SVD-MEL-000123 · Rajesh Kumar · 5 to review · 2 already in SIMS",
      ),
    ).toBeInTheDocument();
  });

  it("uses the singular and Not supplied for a missing mobile", () => {
    people = [
      asha(),
      asha({
        person_key: "pk-two",
        first_name: "Tom",
        last_name: "Courier",
        row_count: 3,
        last_event_time: "2022-03-06T01:00:00",
        review_count: 0,
        contractor_count: 1,
        matched: [{ target_id: "s-9", display_name: "Ravi Bedi", count: 1 }],
        already_count: 1,
        deleted_count: 0,
        invalid_count: 0,
        rows: refs("tom", 3),
      }),
      asha({
        person_key: "pk-three",
        first_name: null,
        last_name: null,
        review_count: 0,
        deleted_count: 1,
        invalid_count: 0,
      }),
    ];
    total = 3;
    render(<Harness />);
    const lines = [...document.querySelectorAll(".import-row__line")];
    expect(lines.map((line) => line.textContent)).toContain(
      "Asha Singh · Not supplied · 1 check-in, 05 Mar 2022",
    );
    expect(lines[0].querySelector(".import-missing")).toHaveTextContent(
      "Not supplied",
    );
    expect(screen.getByText("1 to review")).toBeInTheDocument();
    expect(
      screen.getByText(
        "1 matched to Ravi Bedi · 1 likely contractor · 1 already in SIMS",
      ),
    ).toBeInTheDocument();
    // Only the missing mobile is marked; a missing name stays plain.
    const unnamed = lines.find((line) =>
      line.textContent?.startsWith("Not supplied · Not supplied"),
    )!;
    expect(unnamed.textContent).toBe(
      "Not supplied · Not supplied · 1 check-in, 05 Mar 2022",
    );
    expect(unnamed.querySelectorAll(".import-missing")).toHaveLength(1);
    expect(screen.getByText("1 deleted")).toBeInTheDocument();
  });

  it("opening a person lists only their counted check-ins in words", async () => {
    const person = raj();
    person.rows = [
      { record_id: "r-1", row_version: 2 },
      { record_id: "r-2", row_version: 1 },
    ];
    people = [person];
    total = 1;
    records = [
      record("r-1", 2, "PUBLISHED", 5),
      record("r-2", 1, "SUGGESTIONS_READY", 6),
      record("r-3", 1, "REJECTED", 7),
    ];
    render(<Harness />);
    await openRaj();
    const list = screen.getByRole("table");
    expect(
      within(list).getByText("Matched to Rajesh Kumar"),
    ).toBeInTheDocument();
    expect(within(list).getByText("To review")).toBeInTheDocument();
    expect(
      within(list).queryByText("Deleted: Visitor (not a sevadar)"),
    ).toBeNull();
    expect(
      within(list).getByRole("columnheader", { name: "Check-out" }),
    ).toBeInTheDocument();
    const firstLines = list.querySelectorAll(".import-checkins__main");
    expect(
      [...firstLines].filter((row) =>
        row.textContent?.includes("Not supplied"),
      ),
    ).toHaveLength(2);
  });

  it("says when no one matches the filters", () => {
    render(<Harness />);
    expect(
      screen.getByText("No people match these filters."),
    ).toBeInTheDocument();
  });
});

describe("PeopleTable filters", () => {
  it("hides likely contractors by default", () => {
    render(<Harness />);
    expect(lastFilters()).toEqual({ likely_contractor: "hide" });
    expect(tableCalls[tableCalls.length - 1][1]).toBe(0);
  });

  it("sends each filter as its query value", async () => {
    render(<Harness />);
    await userEvent.type(
      screen.getByLabelText("Search by name or mobile"),
      "raj",
    );
    await waitFor(() => expect(lastFilters().search).toBe("raj"));
    await userEvent.selectOptions(screen.getByLabelText("Status"), "Matched");
    expect(lastFilters().status).toBe("matched");
    await userEvent.selectOptions(
      screen.getByLabelText("Likely contractor"),
      "Show only",
    );
    expect(lastFilters().likely_contractor).toBe("only");
    await userEvent.selectOptions(
      screen.getByLabelText("Source file"),
      "legacy-march.csv (16 Nov 2026)",
    );
    expect(lastFilters().batch_id).toBe("b-1");
    await userEvent.type(screen.getByLabelText("Visitor status"), "Contractor");
    await waitFor(() =>
      expect(lastFilters().visitor_status).toBe("Contractor"),
    );
    fireEvent.change(screen.getByLabelText("From"), {
      target: { value: "2022-03-01" },
    });
    fireEvent.change(screen.getByLabelText("To"), {
      target: { value: "2022-03-31" },
    });
    // Dates are whole days in the centre's time zone, sent as UTC.
    expect(lastFilters()).toMatchObject({
      event_from: "2022-02-28T13:00:00",
      event_to: "2022-03-31T12:59:59",
    });
  });

  it("sorts by most check-ins first and sends only another order", async () => {
    render(<Harness />);
    const sort = screen.getByLabelText("Sort by");
    expect(
      within(sort)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "Most check-ins first",
      "Fewest check-ins first",
      "Most recent check-in first",
      "Oldest check-in first",
    ]);
    expect(sort).toHaveDisplayValue("Most check-ins first");
    expect(lastFilters()).not.toHaveProperty("sort");
    const sent: Record<string, string> = {
      "Fewest check-ins first": "fewest",
      "Most recent check-in first": "recent",
      "Oldest check-in first": "oldest",
    };
    for (const [label, value] of Object.entries(sent)) {
      await userEvent.selectOptions(sort, label);
      expect(lastFilters().sort).toBe(value);
    }
    await userEvent.selectOptions(sort, "Most check-ins first");
    expect(lastFilters()).not.toHaveProperty("sort");
  });

  it("pages 25 people at a time", async () => {
    people = [raj()];
    total = 30;
    render(<Harness />);
    expect(screen.getByText("1 to 25 of 30 people")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(tableCalls[tableCalls.length - 1][1]).toBe(1);
  });
});

describe("PeopleTable permissions", () => {
  it("gives a read-only user no tick box and no action button", async () => {
    people = [raj()];
    total = 1;
    records = [
      record("raj-1", 2, "PUBLISHED", 5),
      record("raj-2", 3, "REJECTED", 6),
      record("raj-3", 4, "SUGGESTIONS_READY", 7),
    ];
    render(<Harness />);
    await openRaj();
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    expect(
      document.querySelector(".import-checkins__typed-row"),
    ).not.toBeNull();
    for (const name of [/^Undo/, /^Restore/, /^Open/]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });

  it("undoes exactly the ticked check-ins", async () => {
    perms = new Set([READ, MATCH]);
    people = [raj()];
    total = 1;
    records = refs("raj", 47).map((ref, n) =>
      record(ref.record_id, ref.row_version, "PUBLISHED", n + 1),
    );
    render(<Harness />);
    await openRaj();
    const boxes = screen.getAllByRole("checkbox", { name: /^Select check-in/ });
    expect(boxes).toHaveLength(47);
    for (const box of boxes.slice(0, 10)) await userEvent.click(box);
    expect(screen.getByText("10 check-ins selected")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Undo selected" }),
    );
    const body = undoMutate.mock.calls[0][0];
    expect(body).toEqual({
      reason: "Undone from the list view",
      rows: refs("raj", 47).slice(0, 10),
    });
  });

  it.each([
    [[READ, MATCH], ["Undo selected"]],
    [
      [READ, MATCH, BULK],
      [
        "Undo selected",
        "Assign to sevadar",
        "Mark as likely contractor",
        "Clear tag",
      ],
    ],
    [
      [READ, MATCH, BULK, DELETE],
      [
        "Undo selected",
        "Assign to sevadar",
        "Delete",
        "Mark as likely contractor",
        "Clear tag",
      ],
    ],
  ])("with %j shows only %j", async (codes, shown) => {
    perms = new Set(codes);
    people = [raj()];
    total = 1;
    render(<Harness />);
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Raj Kumar's check-ins" }),
    );
    expect(screen.getByText("47 check-ins selected")).toBeInTheDocument();
    const all = [
      "Undo selected",
      "Assign to sevadar",
      "Delete",
      "Mark as likely contractor",
      "Clear tag",
    ];
    for (const name of all) {
      const button = screen.queryByRole("button", { name });
      if (shown.includes(name)) expect(button).toBeInTheDocument();
      else expect(button).toBeNull();
    }
  });

  it("gives no tick box when no selection action is allowed", () => {
    perms = new Set([READ, DELETE]);
    people = [raj()];
    total = 1;
    render(<Harness />);
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
  });
});

describe("PeopleTable actions", () => {
  it("warns at Assign when SIMS suggested someone else", async () => {
    perms = new Set([READ, MATCH, BULK]);
    people = [raj(), asha()];
    total = 2;
    render(<Harness />);
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Raj Kumar's check-ins" }),
    );
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Asha Singh's check-ins" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Assign to sevadar" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Raj",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /^SVD-MEL-000001 · Rajesh Kumar/ }),
    );
    expect(
      screen.getByText(
        "For 1 of the selected people, SIMS suggested someone else.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Match all 6 check-ins to Rajesh Kumar",
      }),
    );
    expect(assignMutate.mock.calls[0][0]).toEqual({
      target_id: "s-1",
      rows: [...refs("raj", 47), ...refs("asha", 1)],
    });
  });

  it("marks the selected check-ins as likely contractor", async () => {
    perms = new Set([READ, MATCH, BULK]);
    people = [asha()];
    total = 1;
    render(<Harness />);
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Asha Singh's check-ins" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Mark as likely contractor" }),
    );
    expect(tagMutate.mock.calls[0][0]).toEqual({
      likely_contractor: true,
      record_ids: ["asha-1"],
    });
  });

  it("offers Undo, Restore or Open on each check-in", async () => {
    perms = new Set([READ, MATCH, DELETE]);
    const onOpen = vi.fn();
    people = [raj()];
    total = 1;
    records = [
      record("raj-1", 2, "PUBLISHED", 5),
      record("raj-2", 3, "REJECTED", 6),
      record("raj-3", 4, "SUGGESTIONS_READY", 7),
    ];
    render(<Harness onOpen={onOpen} />);
    await openRaj();
    await userEvent.click(
      screen.getByRole("button", { name: /^Undo check-in/ }),
    );
    expect(undoMutate.mock.calls[0][0]).toEqual({
      reason: "Undone from the list view",
      rows: [{ record_id: "raj-1", row_version: 2 }],
    });
    await userEvent.click(
      screen.getByRole("button", { name: /^Restore check-in/ }),
    );
    expect(restoreMutate.mock.calls[0][0]).toEqual({
      rows: [{ record_id: "raj-2", row_version: 3 }],
    });
    await userEvent.click(
      screen.getByRole("button", { name: /^Open check-in/ }),
    );
    expect(onOpen).toHaveBeenCalledWith("pk-raj");
  });
});

describe("PeopleTable safer bulk actions", () => {
  async function chooseRajesh() {
    await userEvent.click(
      screen.getByRole("button", { name: "Assign to sevadar" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Raj",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /^SVD-MEL-000001 · Rajesh Kumar/ }),
    );
  }

  it("says how many matched check-ins a delete removes from attendance", async () => {
    perms = new Set([READ, MATCH, BULK, DELETE]);
    people = [raj()];
    total = 1;
    render(<Harness />);
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Raj Kumar's check-ins" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(
      screen.getByText(
        "40 of these check-ins are matched. Deleting them also removes them from the sevadar's attendance.",
      ),
    ).toBeInTheDocument();
  });

  it("counts matched check-ins ticked one by one", async () => {
    perms = new Set([READ, MATCH, BULK, DELETE]);
    people = [raj()];
    total = 1;
    records = [
      record("raj-1", 2, "PUBLISHED", 5),
      record("raj-2", 3, "ALREADY_RECORDED", 6),
      record("raj-3", 4, "SUGGESTIONS_READY", 7),
    ];
    render(<Harness />);
    await openRaj();
    for (const box of screen.getAllByRole("checkbox", {
      name: /^Select check-in/,
    })) {
      await userEvent.click(box);
    }
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(
      screen.getByText(
        "1 of these check-ins is matched. Deleting it also removes it from the sevadar's attendance.",
      ),
    ).toBeInTheDocument();
  });

  it("adds no matched line when nothing selected is matched", async () => {
    perms = new Set([READ, MATCH, BULK, DELETE]);
    people = [asha()];
    total = 1;
    render(<Harness />);
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Asha Singh's check-ins" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByRole("dialog")).not.toHaveTextContent("are matched");
    expect(screen.getByRole("dialog")).not.toHaveTextContent("is matched");
  });

  it("assigns only the ticked check-ins still to review", async () => {
    perms = new Set([READ, MATCH, BULK]);
    people = [raj()];
    total = 1;
    records = [
      record("raj-1", 2, "PUBLISHED", 5),
      record("raj-2", 3, "SUGGESTIONS_READY", 6),
    ];
    render(<Harness />);
    await openRaj();
    for (const box of screen.getAllByRole("checkbox", {
      name: /^Select check-in/,
    })) {
      await userEvent.click(box);
    }
    await chooseRajesh();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Match this check-in to Rajesh Kumar",
      }),
    );
    expect(assignMutate.mock.calls[0][0].rows).toEqual([
      { record_id: "raj-2", row_version: 3 },
    ]);
  });

  it("stops Assign when nothing selected is waiting for review", async () => {
    perms = new Set([READ, MATCH, BULK]);
    people = [raj()];
    people[0].review_count = 0;
    total = 1;
    render(<Harness />);
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Select Raj Kumar's check-ins" }),
    );
    await chooseRajesh();
    expect(
      screen.getByText(
        "None of the selected check-ins are waiting for review.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Match/ })).toBeDisabled();
  });
});
