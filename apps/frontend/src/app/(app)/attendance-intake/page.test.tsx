import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import AttendanceImportPage from "./page";

let perms = new Set<string>(["attendance.read"]);
let people = { items: [] as unknown[], total: 0, truncated: false };
const matchMutate = vi.fn();

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centreId: "c-1",
    centre: { id: "c-1", name: "Example Centre" },
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useImportSummary: () => ({ data: undefined, isLoading: false }),
  useImportPeople: () => ({ data: people, isLoading: false, isError: false }),
  useImportActions: () => ({ data: [], isLoading: false }),
  useUndoImportAction: () => ({ mutate: vi.fn(), isPending: false }),
  useCreateAttendanceImport: () => ({ mutate: vi.fn(), isPending: false }),
  useRunMatching: () => ({ mutate: vi.fn(), isPending: false }),
  useMatchPerson: () => ({ mutate: matchMutate, isPending: false }),
  useDeleteRecords: () => ({ mutate: vi.fn(), isPending: false }),
  useSevadarSearch: () => ({ data: undefined, isFetching: false }),
  useImportRecords: () => ({ data: [], isLoading: false }),
  IMPORT_PEOPLE_PAGE_SIZE: 50,
}));

function person(key: string, first: string) {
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
    tagged_count: 0,
    warning_count: 0,
    first_event_time: "2022-03-04T22:04:00",
    last_event_time: "2022-03-04T22:04:00",
    rows: [{ record_id: `${key}-r`, row_version: 1 }],
    candidates: [
      {
        target_id: "s-1",
        display_name: "Rajesh Kumar",
        status: "Active",
        mobile: null,
        email: null,
        signals: ["mobile_exact"],
      },
    ],
    clear: true,
    bulk_acceptable: true,
  };
}

afterEach(() => {
  cleanup();
  perms = new Set(["attendance.read"]);
  people = { items: [], total: 0, truncated: false };
  matchMutate.mockReset();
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
    perms = new Set(["attendance_import.read"]);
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
