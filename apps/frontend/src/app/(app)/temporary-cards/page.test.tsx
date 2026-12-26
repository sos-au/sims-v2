import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TemporaryCardsPage from "./page";

const SETUP_TEXT =
  "Temporary cards are not available: this database's centre is not set. Ask the system administrator to set it.";

let perms = new Set<string>();
let databaseCentre: string | null = "c-db";
const listCentres: Array<string | undefined> = [];
const ALL_CENTRES = [
  { id: "c-top", name: "Top Bar Centre" },
  { id: "c-db", name: "Database Centre" },
];
let centreList = ALL_CENTRES;

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    user: { database_centre_id: databaseCentre },
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[], centre: string | null) =>
      centre === "c-db" && [p].flat().some((x) => perms.has(x)),
  }),
}));

// The top-bar centre is another centre; the page must use the database centre.
vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centreId: "c-top",
    centre: { id: "c-top", name: "Top Bar Centre" },
    centres: centreList,
  }),
}));

vi.mock("@/lib/temporary-subjects-api", () => ({
  useTemporarySubjects: (centreId: string | undefined) => {
    listCentres.push(centreId);
    return {
      data: {
        items: [{ id: "s1", first_name: "Gate", last_name: "Visitor" }],
      },
    };
  },
  useIssueTemporaryCard: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useTransitionTemporaryCard: () => ({ mutate: vi.fn(), isPending: false }),
}));

beforeEach(() => {
  perms = new Set();
  databaseCentre = "c-db";
  centreList = ALL_CENTRES;
  listCentres.length = 0;
});
afterEach(cleanup);

function expectNotFound() {
  expect(
    screen.getByRole("heading", { level: 1, name: "Page not found" }),
  ).toBeTruthy();
  expect(screen.queryByText("Temporary cards")).toBeNull();
  expect(listCentres).toEqual([]);
}

describe("Temporary cards page access", () => {
  it("shows the list without Issue to a read holder", () => {
    perms = new Set(["temporary_profile.read"]);
    render(<TemporaryCardsPage />);
    expect(
      screen.getByRole("heading", { name: "Temporary cards" }),
    ).toBeTruthy();
    expect(screen.getByText("Gate Visitor")).toBeTruthy();
    expect(screen.getByText("Database Centre")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Issue" })).toBeNull();
    expect(listCentres.every((id) => id === "c-db")).toBe(true);
    expect(listCentres.length).toBeGreaterThan(0);
  });

  it("shows the list and Issue to a write holder", () => {
    perms = new Set(["temporary_profile.write"]);
    render(<TemporaryCardsPage />);
    expect(screen.getByText("Gate Visitor")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Issue" })).toBeTruthy();
  });

  // GET /centres needs centre.read, so a role with only these codes gets no names.
  it("hides the Centre label when the centre name is not known", () => {
    perms = new Set(["temporary_profile.write"]);
    centreList = [];
    render(<TemporaryCardsPage />);
    expect(screen.getByText("Gate Visitor")).toBeTruthy();
    expect(screen.queryByText("Centre")).toBeNull();
    expect(screen.queryByText("No centre selected")).toBeNull();
  });

  it("shows Page not found to a user with neither code", () => {
    perms = new Set(["attendance.read", "attendance.import"]);
    render(<TemporaryCardsPage />);
    expectNotFound();
  });

  it("tells a code holder that the database centre is not set", () => {
    perms = new Set(["temporary_profile.read"]);
    databaseCentre = null;
    render(<TemporaryCardsPage />);
    expect(screen.getByRole("alert").textContent).toBe(SETUP_TEXT);
    expect(screen.queryByText("Page not found")).toBeNull();
  });

  it("shows Page not found when neither the code nor the centre is there", () => {
    databaseCentre = null;
    render(<TemporaryCardsPage />);
    expectNotFound();
  });
});
