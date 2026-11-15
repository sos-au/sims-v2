import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AttendanceImportPage from "./page";

let perms = new Set<string>(["attendance.read"]);
let people = { items: [] as unknown[], total: 0, truncated: false };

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
  IMPORT_PEOPLE_PAGE_SIZE: 50,
}));

vi.mock("@/lib/people-api", () => ({
  useSevadar: () => ({ data: undefined, isError: false }),
}));

afterEach(() => {
  cleanup();
  perms = new Set(["attendance.read"]);
  people = { items: [], total: 0, truncated: false };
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
