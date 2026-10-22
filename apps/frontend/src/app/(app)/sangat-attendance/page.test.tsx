import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { feedback } from "@/lib/feedback";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SangatAttendancePage from "./page";
import type { SangatAttendanceRecord } from "@/lib/api-types";

const useSangatAttendance = vi.fn();
const createMutate = vi.fn();
const updateMutate = vi.fn();
const deleteMutate = vi.fn();
const downloadSangatAttendanceCsv = vi.fn();

vi.mock("@/lib/sangat-attendance-api", () => ({
  useSangatAttendance: (...args: unknown[]) => useSangatAttendance(...args),
  useCreateSangatAttendance: () => ({ mutate: createMutate, isPending: false }),
  useUpdateSangatAttendance: () => ({ mutate: updateMutate, isPending: false }),
  useDeleteSangatAttendance: () => ({
    mutate: deleteMutate,
    mutateAsync: (...args: unknown[]) => deleteMutate(...args),
    isPending: false,
  }),
  downloadSangatAttendanceCsv: (...args: unknown[]) =>
    downloadSangatAttendanceCsv(...args),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: vi.fn(), error: vi.fn() },
}));

type TestCentre = { id: string; name: string; timezone: string };

const currentCentre: {
  centre: TestCentre | null;
  centreId: string | null;
  isAllCentres: boolean;
  centres: TestCentre[];
} = {
  centre: {
    id: "centre-1",
    name: "Melbourne",
    timezone: "Australia/Melbourne",
  },
  centreId: "centre-1",
  isAllCentres: false,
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
  currentCentre.isAllCentres = false;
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
  it("does not render an event control and keeps recording disabled until a count is entered", () => {
    render(<SangatAttendancePage />);

    expect(screen.queryByLabelText("Event")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Record attendance/ }),
    ).toBeDisabled();
  });

  it("enables recording once at least one headcount is non-zero", () => {
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Cars parked"), {
      target: { value: "1" },
    });
    expect(
      screen.getByRole("button", { name: /Record attendance/ }),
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
      "Adults · main hall",
      "Adults · family area",
      "Children · family area",
      "Children · story time",
      "Children · life talk",
      "Cars parked",
      "Buses",
      "Comments",
    ]);
  });

  it("submits centre, date and counts without event_id", async () => {
    const user = userEvent.setup({ delay: null });
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: "2026-08-02" },
    });
    fireEvent.change(screen.getByLabelText("Cars parked"), {
      target: { value: "12" },
    });
    await user.type(screen.getByLabelText("Comments"), "Steady turnout");
    await user.click(screen.getByRole("button", { name: /Record attendance/ }));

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

  it("loads history for the active centre", async () => {
    render(<SangatAttendancePage />);

    await waitFor(() =>
      expect(useSangatAttendance).toHaveBeenLastCalledWith(
        "centre-1",
        undefined,
        undefined,
        0,
        100,
        false,
      ),
    );
  });

  it("does not restore an event field when editing", async () => {
    const user = userEvent.setup({ delay: null });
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
    const user = userEvent.setup({ delay: null });
    createMutate.mockImplementation((_body, options) => options?.onSuccess?.());
    render(<SangatAttendancePage />);

    fireEvent.change(screen.getByLabelText("Cars parked"), {
      target: { value: "12" },
    });
    await user.click(screen.getByRole("button", { name: /Record attendance/ }));

    expect(screen.getByLabelText("Cars parked")).toHaveValue(0);
  });

  it("clears pending values after centre changes", async () => {
    const { rerender } = render(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars parked"), {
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

    await waitFor(() =>
      expect(screen.getByLabelText("Cars parked")).toHaveValue(0),
    );
  });

  it("keeps a new-centre draft when an earlier request succeeds", () => {
    let completeRequest: (() => void) | undefined;
    createMutate.mockImplementation((_body, options) => {
      completeRequest = () => options?.onSuccess?.();
    });
    const { rerender } = render(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars parked"), {
      target: { value: "12" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Record attendance/ }));

    currentCentre.centre = {
      id: "centre-2",
      name: "Sydney",
      timezone: "Australia/Sydney",
    };
    currentCentre.centreId = "centre-2";
    currentCentre.centres = [currentCentre.centre];
    rerender(<SangatAttendancePage />);
    fireEvent.change(screen.getByLabelText("Cars parked"), {
      target: { value: "24" },
    });
    completeRequest?.();

    expect(screen.getByLabelText("Cars parked")).toHaveValue(24);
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
    const user = userEvent.setup({ delay: null });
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
    const user = userEvent.setup({ delay: null });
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
    const user = userEvent.setup({ delay: null });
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
    expect(vi.mocked(feedback.success)).not.toHaveBeenCalledWith(
      "Entry updated",
    );
    expect(vi.mocked(feedback.error)).not.toHaveBeenCalledWith(
      "Could not update entry",
    );
  });

  it("rejects a future date on an edited entry", async () => {
    const user = userEvent.setup({ delay: null });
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
    expect(vi.mocked(feedback.error)).toHaveBeenCalledWith(
      "Attendance date cannot be in the future",
    );
  });

  it("requests the next bounded history page", async () => {
    const user = userEvent.setup({ delay: null });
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
        false,
      ),
    );
    expect(screen.getByText("Older entries")).toBeInTheDocument();
    expect(screen.queryByText(/Last entry/)).not.toBeInTheDocument();
  });
});

describe("Sangat attendance with All centres", () => {
  function selectAllCentres() {
    currentCentre.centre = null;
    currentCentre.centreId = null;
    currentCentre.isAllCentres = true;
  }

  // Issue 277: "All" restored from localStorage made the page re-render forever.
  it("renders and pages history when All is selected", async () => {
    const user = userEvent.setup({ delay: null });
    selectAllCentres();
    useSangatAttendance.mockReturnValue({
      data: { total: 101, items: [record()] },
      isLoading: false,
      isFetching: false,
    });
    render(<SangatAttendancePage />);

    expect(
      screen.getByRole("heading", { name: "Sangat Attendance" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() =>
      expect(useSangatAttendance).toHaveBeenLastCalledWith(
        null,
        undefined,
        undefined,
        100,
        100,
        true,
      ),
    );
    expect(screen.getByText("Older entries")).toBeInTheDocument();
  });

  it("survives switching between a centre and All", () => {
    const { rerender } = render(<SangatAttendancePage />);

    selectAllCentres();
    rerender(<SangatAttendancePage />);
    expect(useSangatAttendance).toHaveBeenLastCalledWith(
      null,
      undefined,
      undefined,
      0,
      100,
      true,
    );

    currentCentre.centre = {
      id: "centre-1",
      name: "Melbourne",
      timezone: "Australia/Melbourne",
    };
    currentCentre.centreId = "centre-1";
    currentCentre.isAllCentres = false;
    rerender(<SangatAttendancePage />);
    expect(useSangatAttendance).toHaveBeenLastCalledWith(
      "centre-1",
      undefined,
      undefined,
      0,
      100,
      false,
    );
    expect(screen.getByText("Melbourne")).toBeInTheDocument();
  });
});

describe("Sangat attendance export", () => {
  it("downloads the selected date range", async () => {
    const user = userEvent.setup({ delay: null });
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

  it("downloads active centre history", async () => {
    const user = userEvent.setup({ delay: null });
    downloadSangatAttendanceCsv.mockResolvedValue(undefined);
    render(<SangatAttendancePage />);

    await user.click(screen.getByRole("button", { name: /Download CSV/ }));

    expect(downloadSangatAttendanceCsv).toHaveBeenCalledWith(
      "centre-1",
      undefined,
      undefined,
    );
  });

  it("shows backend export errors", async () => {
    const user = userEvent.setup({ delay: null });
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
      expect(vi.mocked(feedback.error)).toHaveBeenCalledWith({
        title: "Could not download CSV",
        description: "Export exceeds 10,000 rows",
      }),
    );
  });
});
