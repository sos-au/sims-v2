import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SangatAttendancePage from "./page";
import type { SangatAttendanceRecord } from "@/lib/api-types";

const useSangatAttendance = vi.fn();
const createMutate = vi.fn();
const updateMutate = vi.fn();
const downloadSangatAttendanceCsv = vi.fn();

vi.mock("@/lib/sangat-attendance-api", () => ({
  useSangatAttendance: (...args: unknown[]) => useSangatAttendance(...args),
  useCreateSangatAttendance: () => ({ mutate: createMutate, isPending: false }),
  useUpdateSangatAttendance: () => ({ mutate: updateMutate, isPending: false }),
  downloadSangatAttendanceCsv: (...args: unknown[]) =>
    downloadSangatAttendanceCsv(...args),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const currentCentre = {
  centre: {
    id: "centre-1",
    name: "Melbourne",
    timezone: "Australia/Melbourne",
  },
  centreId: "centre-1",
};

vi.mock("@/components/centre-context", () => ({
  useCentre: () => currentCentre,
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => children,
}));

vi.mock("@/lib/with-totp-step-up", () => ({
  withTotpStepUp: (action: () => Promise<unknown>) => action(),
}));

function record(
  overrides: Partial<SangatAttendanceRecord> = {},
): SangatAttendanceRecord {
  return {
    id: "entry-1",
    centre_id: "centre-1",
    attendance_date: "2026-08-02",
    cars: 12,
    adults_main_hall: 200,
    adults_family_area: 40,
    children_family_area: 15,
    children_story_time: 8,
    children_life_talk: 6,
    sangat_in_buses: 30,
    total_adults: 246,
    total_children: 23,
    comments: "Steady turnout",
    ...overrides,
  };
}

beforeEach(() => {
  currentCentre.centre = {
    id: "centre-1",
    name: "Melbourne",
    timezone: "Australia/Melbourne",
  };
  currentCentre.centreId = "centre-1";
  useSangatAttendance.mockReturnValue({
    data: { total: 0, items: [] },
    isLoading: false,
    isFetching: false,
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Sangat attendance form", () => {
  it("does not render an event control and keeps recording available", () => {
    render(<SangatAttendancePage />);

    expect(screen.queryByLabelText("Event")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Record attendance" }),
    ).toBeEnabled();
  });

  it("groups fields without an event row", () => {
    render(<SangatAttendancePage />);
    const form = document.querySelector("form");
    if (!form) throw new Error("attendance form not rendered");
    const labels = Array.from(form.querySelectorAll("label > span:first-child"))
      .map((span) => span.textContent ?? "")
      .filter((label) => label !== "");

    expect(labels).toEqual([
      "Date",
      "Adults — main hall",
      "Adults — family area",
      "Children — family area",
      "Children — story time",
      "Children — life talk",
      "Cars",
      "Sangat in buses",
      "Comments",
    ]);
  });

  it("submits centre, date and counts without event_id", async () => {
    const user = userEvent.setup();
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: "2026-08-02" },
    });
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });
    await user.type(screen.getByLabelText("Comments"), "Steady turnout");
    await user.click(screen.getByRole("button", { name: "Record attendance" }));

    expect(createMutate).toHaveBeenCalledWith(
      expect.objectContaining({
        centre_id: "centre-1",
        attendance_date: "2026-08-02",
        cars: 12,
        comments: "Steady turnout",
      }),
      expect.anything(),
    );
    expect(createMutate.mock.calls[0][0]).not.toHaveProperty("event_id");
  });

  it("does not restore an event field when editing", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
      isFetching: false,
    });
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("button", { name: "Edit" }));

    expect(screen.queryByLabelText("Event")).not.toBeInTheDocument();
  });

  it("clears draft after a successful recording", async () => {
    const user = userEvent.setup();
    createMutate.mockImplementation((_body, options) => options?.onSuccess?.());
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });
    await user.click(screen.getByRole("button", { name: "Record attendance" }));

    expect(screen.getByLabelText("Cars")).toHaveValue(0);
  });

  it("clears pending values after centre changes", async () => {
    const { rerender } = render(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });

    currentCentre.centre = {
      id: "centre-2",
      name: "Sydney",
      timezone: "Australia/Sydney",
    };
    currentCentre.centreId = "centre-2";
    rerender(<SangatAttendancePage />);

    await waitFor(() => expect(screen.getByLabelText("Cars")).toHaveValue(0));
  });
});

describe("Sangat attendance entries", () => {
  it("shows recorded totals without an event column", () => {
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
      isFetching: false,
    });

    render(<SangatAttendancePage />);

    expect(screen.getByText("Steady turnout")).toBeInTheDocument();
    expect(screen.getByText("246")).toBeInTheDocument();
    expect(screen.getByText("23")).toBeInTheDocument();
    expect(screen.queryByText("Event")).not.toBeInTheDocument();
  });

  it("saves an edited entry", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
      isFetching: false,
    });
    updateMutate.mockImplementation((_body, options) => options?.onSuccess?.());

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("12"), {
      target: { value: "14" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({ attendance_date: "2026-08-02", cars: 14 }),
      expect.anything(),
    );
  });
});
