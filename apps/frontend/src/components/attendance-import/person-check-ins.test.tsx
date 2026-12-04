import * as React from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IntakeRecord } from "@/lib/attendance-intake-api";
import { setDisplayTimeZone } from "@/lib/utils";
import { PersonCheckIns } from "./person-check-ins";

let records: Array<Record<string, unknown>> = [];

vi.mock("@/lib/attendance-intake-api", () => ({
  useImportRecords: () => ({
    data: records,
    isLoading: false,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    fetchNextPage: vi.fn(),
  }),
}));

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));

afterEach(() => {
  cleanup();
  setDisplayTimeZone(null);
  records = [];
});

function checkIn(id: string, state: string, end: string | null) {
  return {
    id,
    row_version: 1,
    state,
    person_key: "pk-raj",
    event_time: "2022-03-05T01:04:00",
    event_end_time: end,
    likely_contractor: false,
    matched_sevadar:
      state === "PUBLISHED"
        ? { id: "s-1", display_name: "Rajesh Kumar", status: "Active" }
        : null,
    delete_reason: null,
    validation_warnings: [],
  };
}

function rowsOf(): HTMLElement[] {
  const [, ...body] = within(screen.getByRole("table")).getAllByRole("row");
  return body.filter(
    (row) => !row.classList.contains("import-checkins__typed-row"),
  );
}

function cell(row: HTMLElement, name: string): HTMLElement {
  const found = row.querySelector<HTMLElement>(`.import-checkins__${name}`);
  if (!found) throw new Error(`no ${name} cell`);
  return found;
}

describe("PersonCheckIns stacked rows on phones", () => {
  it("keeps date, times, status and the action in each row, each value named", () => {
    records = [
      checkIn("r-1", "SUGGESTIONS_READY", "2022-03-05T05:30:00"),
      checkIn("r-2", "PUBLISHED", null),
    ];
    render(
      <PersonCheckIns
        id="list"

        personKey="pk-raj"
        select={(record: IntakeRecord) => (
          <input type="checkbox" aria-label={`Select ${record.id}`} />
        )}
        action={(record: IntakeRecord) => (
          <button type="button">Open {record.id}</button>
        )}
      />,
    );

    expect(document.getElementById("list")).toHaveClass(
      "import-checkins--stack",
    );
    const rows = rowsOf();
    expect(rows).toHaveLength(2);
    const expected = [
      ["r-1", "Check-out 04:30 pm", "Status To review"],
      ["r-2", "Check-out Not supplied", "Status Matched to Rajesh Kumar"],
    ];
    rows.forEach((row, n) => {
      const [id, out, status] = expected[n];
      expect(
        within(cell(row, "select")).getByRole("checkbox"),
      ).toHaveAccessibleName(`Select ${id}`);
      expect(cell(row, "date")).toHaveTextContent(/^Date 05 Mar 2022$/);
      expect(cell(row, "in")).toHaveTextContent(/^Check-in 12:04 pm$/);
      expect(cell(row, "out")).toHaveTextContent(out);
      expect(cell(row, "status")).toHaveTextContent(status);
      expect(within(cell(row, "action")).getByRole("button")).toHaveTextContent(
        `Open ${id}`,
      );
      for (const [name, label] of [
        ["date", "Date"],
        ["in", "Check-in"],
        ["out", "Check-out"],
        ["status", "Status"],
      ]) {
        expect(within(cell(row, name)).getByText(label)).toHaveClass(
          "import-checkins__label",
        );
      }
    });
  });

  it("stacks a read-only list without tick box or action", () => {
    records = [checkIn("r-1", "SUGGESTIONS_READY", null)];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    const [row] = rowsOf();
    expect(row.querySelector(".import-checkins__select")).toBeNull();
    expect(row.querySelector(".import-checkins__action")).toBeNull();
    expect(cell(row, "date")).toHaveTextContent("05 Mar 2022");
    expect(cell(row, "in")).toHaveTextContent("12:04 pm");
    expect(cell(row, "out")).toHaveTextContent("Not supplied");
    expect(cell(row, "status")).toHaveTextContent("To review");
  });
});

const HIDDEN = "(different from most of this person's check-ins)";

function typed(
  id: string,
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    ...checkIn(id, "SUGGESTIONS_READY", null),
    source_row_reference: `old-${id}`,
    raw_first_name: "Raj",
    raw_last_name: "Kumar",
    raw_mobile: "0412 345 679",
    raw_email: "raj@example.org",
    raw_visitor_status: "SEVADAR",
    raw_company_name: "Acme",
    raw_vaccination_status: "Yes",
    raw_signed_declaration: "Yes",
    raw_centre_location: "Example Centre",
    corrected_first_name: null,
    corrected_last_name: null,
    corrected_mobile: null,
    corrected_email: null,
    ...overrides,
  };
}

function typedRow(row: HTMLElement): HTMLElement {
  const next = row.nextElementSibling as HTMLElement | null;
  if (!next || !next.classList.contains("import-checkins__typed-row")) {
    throw new Error("no typed line");
  }
  return next;
}

function field(line: HTMLElement, label: string): HTMLElement {
  const term = within(line).getByText(label, { selector: "dt" });
  return term.parentElement as HTMLElement;
}

describe("PersonCheckIns typed line", () => {
  it("shows what was typed on each check-in under the first line", () => {
    records = [typed("r-1")];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    const line = typedRow(rowsOf()[0]);
    expect(field(line, "First name")).toHaveTextContent("First name Raj");
    expect(field(line, "Last name")).toHaveTextContent("Last name Kumar");
    expect(field(line, "Mobile")).toHaveTextContent("Mobile 0412 345 679");
    expect(field(line, "Email")).toHaveTextContent("Email raj@example.org");
    expect(field(line, "Visitor status")).toHaveTextContent(
      "Visitor status SEVADAR",
    );
    expect(field(line, "Company name")).toHaveTextContent("Company name Acme");
    expect(field(line, "Old system ID")).toHaveTextContent(
      "Old system ID old-r-1",
    );
    expect(line).not.toHaveTextContent(/accination|eclaration|Example Centre/);
  });

  it("says Not supplied for an empty value and for a blank old ID", () => {
    records = [
      typed("r-1", {
        raw_email: "  ",
        raw_company_name: null,
        validation_warnings: ["missing_source_id"],
      }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    const line = typedRow(rowsOf()[0]);
    expect(field(line, "Email")).toHaveTextContent("Email Not supplied");
    expect(field(line, "Company name")).toHaveTextContent(
      "Company name Not supplied",
    );
    expect(field(line, "Old system ID")).toHaveTextContent(
      "Old system ID Not supplied",
    );
    // A missing email is marked; other missing values stay grey.
    expect(
      field(line, "Email").querySelector(".import-missing"),
    ).not.toBeNull();
    expect(
      field(line, "Company name").querySelector(".import-missing"),
    ).toBeNull();
  });

  it("shows a correction after its field", () => {
    records = [
      typed("r-1", {
        raw_mobile: "0412 345 6",
        corrected_mobile: "0412 345 679",
      }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    expect(field(typedRow(rowsOf()[0]), "Mobile")).toHaveTextContent(
      "Mobile 0412 345 6 Corrected in the old error file: 0412 345 679",
    );
  });

  it("marks a value that differs from the most common one, for eyes and readers", () => {
    records = [
      typed("r-1"),
      typed("r-2"),
      typed("r-3", { raw_email: "other@example.org" }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    const [one, , three] = rowsOf();
    const odd = field(typedRow(three), "Email");
    expect(odd.querySelector("strong")).toHaveTextContent("other@example.org");
    expect(odd).toHaveTextContent(HIDDEN);
    expect(within(odd).getByText(HIDDEN)).toHaveClass("sr-only");
    const usual = field(typedRow(one), "Email");
    expect(usual.querySelector("strong")).toBeNull();
    expect(usual).not.toHaveTextContent(HIDDEN);
    expect(field(typedRow(three), "Mobile").querySelector("strong")).toBeNull();
  });

  it("compares trimmed, ignoring case and extra spaces, and mobiles by digits", () => {
    records = [
      typed("r-1"),
      typed("r-2", {
        raw_first_name: "  raj ",
        raw_mobile: "0412345679",
        raw_company_name: "ACME",
      }),
      typed("r-3", { raw_last_name: "KUMAR", raw_mobile: "0412-345-679" }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    for (const row of rowsOf()) {
      expect(typedRow(row).querySelectorAll("strong")).toHaveLength(0);
    }
  });

  it("treats a mobile with a country prefix as the same as one with a leading zero", () => {
    records = [
      typed("r-1"),
      typed("r-2", { raw_mobile: "+61 412 345 679" }),
      typed("r-3", { raw_mobile: "0412 345 679" }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    for (const row of rowsOf()) {
      expect(typedRow(row).querySelectorAll("strong")).toHaveLength(0);
    }
  });

  it("counts empty against non-empty as different", () => {
    records = [
      typed("r-1"),
      typed("r-2"),
      typed("r-3", { raw_visitor_status: "" }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    const odd = field(typedRow(rowsOf()[2]), "Visitor status");
    expect(odd.querySelector("strong")).toHaveTextContent("Not supplied");
  });

  it("marks nothing for a tie or for a single check-in", () => {
    records = [typed("r-1"), typed("r-2", { raw_email: "other@example.org" })];
    const { rerender } = render(
      <PersonCheckIns id="list" personKey="pk-raj" />,
    );
    expect(document.querySelectorAll("strong")).toHaveLength(0);

    records = [typed("r-1")];
    rerender(<PersonCheckIns id="list2" personKey="pk-raj" />);
    expect(document.querySelectorAll("strong")).toHaveLength(0);
  });

  it("compares only the check-ins in the shown list", () => {
    records = [
      typed("r-1"),
      typed("r-2"),
      typed("r-3", { raw_email: "other@example.org" }),
      typed("r-4", { raw_email: "other@example.org" }),
      typed("r-5", { raw_email: "other@example.org" }),
    ];
    render(
      <PersonCheckIns
        id="list"
        personKey="pk-raj"
        rowIds={new Set(["r-1", "r-2", "r-3"])}
      />,
    );

    const rows = rowsOf();
    expect(rows).toHaveLength(3);
    expect(
      field(typedRow(rows[2]), "Email").querySelector("strong"),
    ).not.toBeNull();
  });
});

describe("PersonCheckIns typed line marks", () => {
  it("counts a mobile with no digits as different from an empty one", () => {
    records = [
      typed("r-1", { raw_mobile: "" }),
      typed("r-2", { raw_mobile: " " }),
      typed("r-3", { raw_mobile: "n/a" }),
    ];
    render(<PersonCheckIns id="list" personKey="pk-raj" />);

    const [, , three] = rowsOf();
    expect(
      field(typedRow(three), "Mobile").querySelector("strong"),
    ).toHaveTextContent("n/a");
    expect(document.querySelectorAll("strong")).toHaveLength(1);
  });

  it("gives the same marks when the list is re-rendered", () => {
    records = [
      typed("r-1"),
      typed("r-2"),
      typed("r-3", { raw_email: "other@example.org" }),
    ];
    const { rerender } = render(
      <PersonCheckIns id="list" personKey="pk-raj" />,
    );
    rerender(<PersonCheckIns id="list" personKey="pk-raj" />);
    expect(document.querySelectorAll("strong")).toHaveLength(1);
  });
});
