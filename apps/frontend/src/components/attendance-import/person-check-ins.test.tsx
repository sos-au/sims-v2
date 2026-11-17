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
  return body;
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
        centreId="c-1"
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
    render(<PersonCheckIns id="list" centreId="c-1" personKey="pk-raj" />);

    const [row] = rowsOf();
    expect(row.querySelector(".import-checkins__select")).toBeNull();
    expect(row.querySelector(".import-checkins__action")).toBeNull();
    expect(cell(row, "date")).toHaveTextContent("05 Mar 2022");
    expect(cell(row, "in")).toHaveTextContent("12:04 pm");
    expect(cell(row, "out")).toHaveTextContent("Not supplied");
    expect(cell(row, "status")).toHaveTextContent("To review");
  });
});
