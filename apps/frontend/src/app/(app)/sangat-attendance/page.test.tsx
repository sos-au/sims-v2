import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SangatAttendancePage from "./page";
import type { SangatEvent } from "@/lib/api-types";

const useSangatEvents = vi.fn();

vi.mock("@/lib/sangat-attendance-api", () => ({
  useSangatEvents: (centreId: string | null) => useSangatEvents(centreId),
  useSangatAttendance: () => ({
    data: { total: 0, items: [] },
    isLoading: false,
  }),
  useCreateSangatAttendance: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSangatAttendance: () => ({ mutate: vi.fn(), isPending: false }),
  downloadSangatAttendanceCsv: vi.fn(),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: {
      id: "centre-1",
      name: "Melbourne",
      timezone: "Australia/Melbourne",
    },
    centreId: "centre-1",
  }),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => children,
}));

function event(id: string, name: string): SangatEvent {
  return { id, name } as SangatEvent;
}

beforeEach(() => {
  useSangatEvents.mockReturnValue({ data: [], isLoading: false });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Sangat attendance event picker", () => {
  it("shows the event dropdown when the centre has a single event", () => {
    useSangatEvents.mockReturnValue({
      data: [event("event-1", "Melbourne Sunday satsang")],
      isLoading: false,
    });

    render(<SangatAttendancePage />);

    const picker = screen.getByLabelText("Event");
    expect(picker).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Melbourne Sunday satsang" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Record attendance" }),
    ).toBeEnabled();
  });

  it("shows the event dropdown when the centre has several events", () => {
    useSangatEvents.mockReturnValue({
      data: [
        event("event-1", "Sunday satsang"),
        event("event-2", "Youth satsang"),
      ],
      isLoading: false,
    });

    render(<SangatAttendancePage />);

    expect(screen.getByLabelText("Event")).toBeInTheDocument();
    expect(screen.getAllByRole("option")).toHaveLength(2);
  });

  it("explains why recording is blocked when the centre has no events", () => {
    useSangatEvents.mockReturnValue({ data: [], isLoading: false });

    render(<SangatAttendancePage />);

    expect(
      screen.getByRole("button", { name: "Record attendance" }),
    ).toBeDisabled();
    expect(screen.getByText(/no event/i)).toBeInTheDocument();
  });
});

describe("Sangat attendance form layout", () => {
  function rowLabels(): string[][] {
    const form = document.querySelector("form");
    if (!form) throw new Error("attendance form not rendered");
    return Array.from(form.querySelectorAll(":scope > .row")).map((row) =>
      Array.from(row.querySelectorAll("label > span:first-child")).map(
        (span) => span.textContent ?? "",
      ),
    );
  }

  it("groups the entry fields into date/event, adults, children and vehicles", () => {
    useSangatEvents.mockReturnValue({
      data: [event("event-1", "Sunday satsang")],
      isLoading: false,
    });

    render(<SangatAttendancePage />);

    expect(rowLabels()).toEqual([
      ["Date", "Event"],
      ["Adults — main hall", "Adults — family area"],
      [
        "Children — family area",
        "Children — story time",
        "Children — life talk",
      ],
      ["Cars", "Sangat in buses"],
      ["Comments"],
      [],
    ]);
  });

  it("puts the submit button on its own row", () => {
    useSangatEvents.mockReturnValue({
      data: [event("event-1", "Sunday satsang")],
      isLoading: false,
    });

    render(<SangatAttendancePage />);

    const button = screen.getByRole("button", { name: "Record attendance" });
    const row = button.closest(".row");
    expect(row).not.toBeNull();
    expect(row?.querySelectorAll("input, select")).toHaveLength(0);
  });
});
