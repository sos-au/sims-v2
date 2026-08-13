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
  centres: [
    {
      id: "centre-1",
      name: "Melbourne",
      timezone: "Australia/Melbourne",
    },
  ],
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
  currentCentre.centres = [currentCentre.centre];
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

  it("groups fields with explicit entry centre and no event row", () => {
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
    expect(
      screen.getByRole("combobox", { name: "Entry centre" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("combobox", { name: "Entry centre" }),
    ).toHaveAttribute("aria-required", "true");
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

  it("uses selected entry centre timezone for untouched date", async () => {
    const user = userEvent.setup();
    currentCentre.centres = [
      currentCentre.centre,
      {
        id: "centre-2",
        name: "Sydney",
        timezone: "Australia/Sydney",
      },
    ];
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("combobox", { name: "Entry centre" }));
    const sydney = Array.from(
      document.querySelectorAll('[role="option"]'),
    ).find((option) => option.textContent === "Sydney");
    if (!sydney) throw new Error("Sydney option not rendered");
    await user.click(sydney);
    await user.click(screen.getByRole("button", { name: "Record attendance" }));

    expect(createMutate).toHaveBeenCalledWith(
      expect.objectContaining({ centre_id: "centre-2" }),
      expect.anything(),
    );
  });

  it("loads history for selected entry centre", async () => {
    const user = userEvent.setup();
    currentCentre.centres = [
      currentCentre.centre,
      {
        id: "centre-2",
        name: "Sydney",
        timezone: "Australia/Sydney",
      },
    ];
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("combobox", { name: "Entry centre" }));
    const sydney = Array.from(
      document.querySelectorAll('[role="option"]'),
    ).find((option) => option.textContent === "Sydney");
    if (!sydney) throw new Error("Sydney option not rendered");
    await user.click(sydney);

    expect(
      screen.getByText("Congregation headcounts · Sydney"),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(useSangatAttendance).toHaveBeenLastCalledWith(
        "centre-2",
        undefined,
        undefined,
        0,
        100,
      ),
    );
  });

  it("clears draft when entry centre changes", async () => {
    const user = userEvent.setup();
    currentCentre.centres = [
      currentCentre.centre,
      {
        id: "centre-2",
        name: "Sydney",
        timezone: "Australia/Sydney",
      },
    ];
    render(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });

    await user.click(screen.getByRole("combobox", { name: "Entry centre" }));
    const sydney = Array.from(
      document.querySelectorAll('[role="option"]'),
    ).find((option) => option.textContent === "Sydney");
    if (!sydney) throw new Error("Sydney option not rendered");
    await user.click(sydney);

    expect(screen.getByLabelText("Cars")).toHaveValue(0);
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
    currentCentre.centres = [currentCentre.centre];
    rerender(<SangatAttendancePage />);

    await waitFor(() => expect(screen.getByLabelText("Cars")).toHaveValue(0));
  });

  it("keeps a new-centre draft when an earlier request succeeds", () => {
    let completeRequest: (() => void) | undefined;
    createMutate.mockImplementation((_body, options) => {
      completeRequest = () => options?.onSuccess?.();
    });
    const { rerender } = render(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Record attendance" }));

    currentCentre.centre = {
      id: "centre-2",
      name: "Sydney",
      timezone: "Australia/Sydney",
    };
    currentCentre.centreId = "centre-2";
    currentCentre.centres = [currentCentre.centre];
    rerender(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "24" },
    });
    completeRequest?.();

    expect(screen.getByLabelText("Cars")).toHaveValue(24);
  });

  it("keeps newer draft after switching centre away and back", async () => {
    const user = userEvent.setup();
    let completeRequest: (() => void) | undefined;
    currentCentre.centres = [
      currentCentre.centre,
      {
        id: "centre-2",
        name: "Sydney",
        timezone: "Australia/Sydney",
      },
    ];
    createMutate.mockImplementation((_body, options) => {
      completeRequest = () => options?.onSuccess?.();
    });
    render(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "12" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Record attendance" }));

    await user.click(screen.getByRole("combobox", { name: "Entry centre" }));
    const sydney = Array.from(
      document.querySelectorAll('[role="option"]'),
    ).find((option) => option.textContent === "Sydney");
    if (!sydney) throw new Error("Sydney option not rendered");
    fireEvent.mouseDown(sydney);
    await user.click(screen.getByLabelText("Cars"));
    const entryCentre = screen.getByLabelText("Entry centre");
    fireEvent.focus(entryCentre);
    const melbourne = Array.from(
      document.querySelectorAll('[role="option"]'),
    ).find((option) => option.textContent === "Melbourne");
    if (!melbourne) throw new Error("Melbourne option not rendered");
    fireEvent.mouseDown(melbourne);
    fireEvent.change(screen.getByLabelText("Cars"), {
      target: { value: "24" },
    });
    expect(completeRequest).toBeDefined();
    completeRequest!();

    expect(screen.getByLabelText("Cars")).toHaveValue(24);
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

  it("keeps newer edits when an earlier update succeeds", async () => {
    const user = userEvent.setup();
    let completeRequest: (() => void) | undefined;
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
      isFetching: false,
    });
    updateMutate.mockImplementation((_body, options) => {
      completeRequest = () => options?.onSuccess?.();
    });

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.change(screen.getByDisplayValue("12"), {
      target: { value: "14" },
    });
    expect(completeRequest).toBeDefined();
    completeRequest!();

    expect(screen.getByDisplayValue("14")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
  });

  it("ignores update success after editor unmounts", async () => {
    const user = userEvent.setup();
    const callbacks: {
      onSuccess?: () => void;
      onError?: () => void;
    }[] = [];
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
      isFetching: false,
    });
    updateMutate.mockImplementation((_body, options) => {
      callbacks.push(options);
    });

    render(<SangatAttendancePage />);
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("button", { name: "Edit" }));
    expect(callbacks[0]).toBeDefined();
    callbacks[0].onSuccess?.();
    callbacks[0].onError?.();

    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
    expect(vi.mocked(toast.success)).not.toHaveBeenCalledWith("Entry updated");
    expect(vi.mocked(toast.error)).not.toHaveBeenCalledWith(
      "Could not update entry",
    );
  });

  it("rejects a future date on an edited entry", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 1, items: [record()] },
      isLoading: false,
      isFetching: false,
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

  it("requests the next bounded history page", async () => {
    const user = userEvent.setup();
    useSangatAttendance.mockReturnValue({
      data: { total: 101, items: [record()] },
      isLoading: false,
      isFetching: false,
    });
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() =>
      expect(useSangatAttendance).toHaveBeenLastCalledWith(
        "centre-1",
        undefined,
        undefined,
        100,
        100,
      ),
    );
  });
});

describe("Sangat attendance export", () => {
  it("downloads the selected date range", async () => {
    const user = userEvent.setup();
    downloadSangatAttendanceCsv.mockResolvedValue(undefined);
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Export from"), {
      target: { value: "2020-01-01" },
    });
    fireEvent.change(screen.getByLabelText("Export to"), {
      target: { value: "2020-01-31" },
    });
    await user.click(screen.getByRole("button", { name: /Download CSV/ }));

    expect(downloadSangatAttendanceCsv).toHaveBeenCalledWith(
      "centre-1",
      "2020-01-01",
      "2020-01-31",
    );
  });

  it("downloads selected entry centre history", async () => {
    const user = userEvent.setup();
    currentCentre.centres = [
      currentCentre.centre,
      {
        id: "centre-2",
        name: "Sydney",
        timezone: "Australia/Sydney",
      },
    ];
    downloadSangatAttendanceCsv.mockResolvedValue(undefined);
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("combobox", { name: "Entry centre" }));
    const sydney = Array.from(
      document.querySelectorAll('[role="option"]'),
    ).find((option) => option.textContent === "Sydney");
    if (!sydney) throw new Error("Sydney option not rendered");
    await user.click(sydney);
    await user.click(screen.getByRole("button", { name: /Download CSV/ }));

    expect(downloadSangatAttendanceCsv).toHaveBeenCalledWith(
      "centre-2",
      undefined,
      undefined,
    );
  });

  it("shows backend export errors", async () => {
    const user = userEvent.setup();
    downloadSangatAttendanceCsv.mockRejectedValue({
      response: {
        data: new Blob([
          JSON.stringify({ detail: "Export exceeds 10,000 rows" }),
        ]),
      },
    });
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("button", { name: /Download CSV/ }));

    await waitFor(() =>
      expect(vi.mocked(toast.error)).toHaveBeenCalledWith(
        "Export exceeds 10,000 rows",
      ),
    );
  });
});
