import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SangatAttendancePage from "./page";
import type { SangatAttendanceRecord, SangatEvent } from "@/lib/api-types";

const useSangatEvents = vi.fn();
const refetchEvents = vi.fn();
const useSangatAttendance = vi.fn();
const createMutate = vi.fn();
const updateMutate = vi.fn();
const downloadSangatAttendanceCsv = vi.fn();

vi.mock("@/lib/sangat-attendance-api", () => ({
  useSangatEvents: (centreId: string | null) => useSangatEvents(centreId),
  useSangatAttendance: (centreId: string | null) =>
    useSangatAttendance(centreId),
  useCreateSangatAttendance: () => ({ mutate: createMutate, isPending: false }),
  useUpdateSangatAttendance: () => ({ mutate: updateMutate, isPending: false }),
  downloadSangatAttendanceCsv: (centreId: string | null) =>
    downloadSangatAttendanceCsv(centreId),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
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

// Keeps the axios client and the MFA challenge bus out of this render.
vi.mock("@/lib/with-totp-step-up", () => ({
  withTotpStepUp: (action: () => Promise<unknown>) => action(),
}));

function event(id: string, name: string): SangatEvent {
  return { id, name } as SangatEvent;
}

function record(
  overrides: Partial<SangatAttendanceRecord> = {},
): SangatAttendanceRecord {
  return {
    id: "entry-1",
    event_id: "event-1",
    attendance_date: "2026-08-02",
    cars: 12,
    adults_main_hall: 200,
    adults_family_area: 40,
    children_family_area: 15,
    children_story_time: 8,
    children_life_talk: 6,
    sangat_in_buses: 30,
    total_adults: 240,
    total_children: 29,
    comments: "Steady turnout",
    ...overrides,
  } as SangatAttendanceRecord;
}

beforeEach(() => {
  useSangatEvents.mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
    refetch: refetchEvents,
  });
  useSangatAttendance.mockReturnValue({
    data: { total: 0, items: [] },
    isLoading: false,
  });
  refetchEvents.mockReset();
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
    expect(screen.getByText(/no active satsang event/i)).toBeInTheDocument();
  });

  it("shows event loading failures and retries the request", async () => {
    const user = userEvent.setup();
    useSangatEvents.mockReturnValue({
      data: [],
      isLoading: false,
      isError: true,
      refetch: refetchEvents,
    });

    render(<SangatAttendancePage />);

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not load attendance events.",
    );
    expect(screen.queryByText(/no event exists/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetchEvents).toHaveBeenCalledOnce();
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

describe("Sangat attendance entry", () => {
  beforeEach(() => {
    useSangatEvents.mockReturnValue({
      data: [event("event-1", "Sunday satsang"), event("event-2", "Youth")],
      isLoading: false,
    });
  });

  it("submits the typed counts against the selected event and date", async () => {
    const user = userEvent.setup();
    render(<SangatAttendancePage />);

    await user.selectOptions(screen.getByLabelText("Event"), "event-2");
    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: "2026-08-02" },
    });
    for (const [label, value] of [
      ["Cars", "12"],
      ["Adults — main hall", "200"],
      ["Adults — family area", "40"],
      ["Children — family area", "15"],
      ["Children — story time", "8"],
      ["Children — life talk", "6"],
      ["Sangat in buses", "30"],
    ]) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }
    await user.type(screen.getByLabelText("Comments"), "Steady turnout");

    await user.click(screen.getByRole("button", { name: "Record attendance" }));

    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(createMutate.mock.calls[0][0]).toEqual({
      centre_id: "centre-1",
      event_id: "event-2",
      attendance_date: "2026-08-02",
      cars: 12,
      adults_main_hall: 200,
      adults_family_area: 40,
      children_family_area: 15,
      children_story_time: 8,
      children_life_talk: 6,
      sangat_in_buses: 30,
      comments: "Steady turnout",
    });
  });

  it("stops the date picker at today", () => {
    render(<SangatAttendancePage />);

    // Constraint validation blocks the submit, so the runtime guard in submit()
    // only catches values set outside the picker.
    const date = screen.getByLabelText("Date");
    expect(date).toHaveAttribute("max", date.getAttribute("value"));
    expect(date).toBeRequired();
  });

  it("clears the form after a recorded entry", async () => {
    const user = userEvent.setup();
    createMutate.mockImplementation((_body, options) =>
      options?.onSuccess?.({ id: "entry-1" }),
    );
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });
    await user.click(screen.getByRole("button", { name: "Record attendance" }));

    expect(vi.mocked(toast.success)).toHaveBeenCalledWith(
      "Attendance recorded",
    );
    expect(screen.getByLabelText("Cars")).toHaveValue(0);
  });

  it("reports the backend reason when recording fails", async () => {
    const user = userEvent.setup();
    createMutate.mockImplementation((_body, options) =>
      options?.onError?.({
        response: { data: { detail: "Entry already exists for that date" } },
      }),
    );
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("button", { name: "Record attendance" }));

    expect(vi.mocked(toast.error)).toHaveBeenCalledWith(
      "Entry already exists for that date",
    );
  });
});

describe("Sangat attendance entries table", () => {
  beforeEach(() => {
    useSangatEvents.mockReturnValue({
      data: [event("event-1", "Sunday satsang")],
      isLoading: false,
    });
  });

  it("shows a loading row while entries load", () => {
    useSangatAttendance.mockReturnValue({ data: undefined, isLoading: true });

    render(<SangatAttendancePage />);

    expect(screen.getByText("Loading…")).toBeInTheDocument();
  });

  it("shows recorded totals for each entry", () => {
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
    });

    render(<SangatAttendancePage />);

    expect(screen.getByText("Steady turnout")).toBeInTheDocument();
    expect(screen.getByText("240")).toBeInTheDocument();
    expect(screen.getByText("29")).toBeInTheDocument();
  });

  it("saves an edited entry and leaves edit mode", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
    });
    updateMutate.mockImplementation((_body, options) =>
      options?.onSuccess?.({ id: "entry-1" }),
    );

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: "Edit" }));

    fireEvent.change(screen.getByDisplayValue("12"), {
      target: { value: "14" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(updateMutate.mock.calls[0][0]).toMatchObject({
      attendance_date: "2026-08-02",
      cars: 14,
      comments: "Steady turnout",
    });
    expect(vi.mocked(toast.success)).toHaveBeenCalledWith("Entry updated");
    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });

  it("rejects a future date on an edited entry", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
    });

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: "Edit" }));

    fireEvent.change(screen.getByDisplayValue("2026-08-02"), {
      target: { value: "2999-01-01" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(updateMutate).not.toHaveBeenCalled();
    expect(vi.mocked(toast.error)).toHaveBeenCalledWith(
      "Attendance date cannot be in the future",
    );
  });

  it("leaves edit mode without saving when cancelled", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
    });

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(updateMutate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });
});

describe("Sangat attendance export", () => {
  beforeEach(() => {
    useSangatEvents.mockReturnValue({
      data: [event("event-1", "Sunday satsang")],
      isLoading: false,
    });
  });

  it("downloads the CSV for the current centre", async () => {
    const user = userEvent.setup();
    downloadSangatAttendanceCsv.mockResolvedValue(undefined);

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: /Download CSV/ }));

    expect(downloadSangatAttendanceCsv).toHaveBeenCalledWith("centre-1");
  });

  it("reports a failed download", async () => {
    const user = userEvent.setup();
    downloadSangatAttendanceCsv.mockRejectedValue(new Error("network"));

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: /Download CSV/ }));

    await waitFor(() =>
      expect(vi.mocked(toast.error)).toHaveBeenCalledWith(
        "Could not download CSV",
      ),
    );
  });
});
