import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SevadarAttendanceReportPage from "./page";

const { useSevadarAttendanceReport, downloadSevadarAttendanceCsv } = vi.hoisted(
  () => ({
    useSevadarAttendanceReport: vi.fn(),
    downloadSevadarAttendanceCsv: vi.fn(),
  }),
);

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { name: "Melbourne" },
    centreId: "centre-1",
    isAllCentres: false,
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ can: () => true, isLoading: false }),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: React.ReactNode }) => children,
}));

vi.mock("@/lib/attendance-report-api", () => ({
  useSevadarAttendanceReport,
  downloadSevadarAttendanceCsv,
}));

vi.mock("@/lib/allocation-api", () => ({
  useReportEvents: () => ({
    data: [
      { id: "event-satsang", name: "Satsang", event_type_id: "type-satsang" },
      {
        id: "event-bhandara",
        name: "Bhandara",
        event_type_id: "type-bhandara",
      },
    ],
  }),
}));

// The same area names repeat under each event type's category.
vi.mock("@/lib/areas-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/areas-api")>()),
  useSevaAreaFullTree: () => ({
    data: [
      {
        id: "cat-satsang-property",
        name: "Property",
        event_type_id: "type-satsang",
        children: [
          {
            id: "sat-parking",
            name: "Parking",
            children: [{ id: "sat-gate", name: "Gate", children: [] }],
          },
          { id: "sat-bav", name: "BAV", children: [] },
        ],
      },
      {
        id: "cat-bhandara-property",
        name: "Property",
        event_type_id: "type-bhandara",
        children: [{ id: "bha-bav", name: "BAV", children: [] }],
      },
    ],
  }),
}));

beforeEach(() => {
  useSevadarAttendanceReport.mockReturnValue({
    data: { rows: [], summary: { sevadar_count: 0 } },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  });
  downloadSevadarAttendanceCsv.mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function lastFilters() {
  return useSevadarAttendanceReport.mock.lastCall?.[0];
}

function optionTexts(label: string) {
  const select = screen.getByLabelText(label) as HTMLSelectElement;
  return Array.from(select.options).map((o) => o.text);
}

function openMoreFilters() {
  render(<SevadarAttendanceReportPage />);
  fireEvent.click(screen.getByRole("button", { name: "More filters" }));
}

describe("SevadarAttendanceReportPage seva filters", () => {
  it("narrows category and seva area by event and filters the CSV", async () => {
    openMoreFilters();
    expect(optionTexts("Category")).toEqual([
      "All categories",
      "Property · Satsang",
      "Property · Bhandara",
    ]);

    fireEvent.change(screen.getByLabelText("Event"), {
      target: { value: "event-satsang" },
    });
    expect(optionTexts("Category")).toEqual(["All categories", "Property"]);
    expect(optionTexts("Seva area")).toEqual([
      "All seva areas",
      "BAV",
      "Parking · Gate",
    ]);

    fireEvent.change(screen.getByLabelText("Category"), {
      target: { value: "cat-satsang-property" },
    });
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "sat-bav" },
    });
    expect(lastFilters()).toMatchObject({
      eventTypeId: "type-satsang",
      category: "Property",
      sevaAreaId: "sat-bav",
    });

    fireEvent.click(screen.getByRole("button", { name: /Download CSV/ }));
    await vi.waitFor(() =>
      expect(downloadSevadarAttendanceCsv).toHaveBeenCalledWith(
        expect.objectContaining({
          eventTypeId: "type-satsang",
          category: "Property",
          sevaAreaId: "sat-bav",
        }),
      ),
    );
  });

  it("clears the category and seva area when the event changes", () => {
    openMoreFilters();
    fireEvent.change(screen.getByLabelText("Event"), {
      target: { value: "event-satsang" },
    });
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "sat-bav" },
    });

    fireEvent.change(screen.getByLabelText("Event"), {
      target: { value: "event-bhandara" },
    });

    expect(lastFilters()).toMatchObject({
      eventTypeId: "type-bhandara",
      category: null,
      sevaAreaId: null,
    });
  });

  it("allows several quarters and weekdays", () => {
    openMoreFilters();
    fireEvent.click(screen.getByRole("checkbox", { name: "Q1" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Q3" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Sat" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Mon" }));

    expect(lastFilters()).toMatchObject({ quarter: [1, 3], weekday: [1, 6] });

    fireEvent.click(screen.getByRole("checkbox", { name: "Q1" }));
    expect(lastFilters().quarter).toEqual([3]);
  });

  it("offers days under By Days with no separate weekend filter", () => {
    openMoreFilters();

    expect(screen.getByLabelText("By Year")).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "By Quarter" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "By Days" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Sat–Sun" })).toBeNull();

    fireEvent.click(screen.getByRole("checkbox", { name: "Sat" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Sun" }));
    expect(lastFilters()).toMatchObject({ weekday: [6, 7] });
    expect(lastFilters()).not.toHaveProperty("weekend");
  });

  it("clears every filter with Clear All", () => {
    openMoreFilters();
    fireEvent.change(screen.getByLabelText("Event"), {
      target: { value: "event-satsang" },
    });
    fireEvent.change(screen.getByLabelText("Seva area"), {
      target: { value: "sat-bav" },
    });
    fireEvent.click(screen.getByRole("checkbox", { name: "Q2" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tue" }));

    fireEvent.click(screen.getByRole("button", { name: "Clear All" }));

    expect(lastFilters()).toMatchObject({
      eventTypeId: null,
      category: null,
      sevaAreaId: null,
      quarter: [],
      weekday: [],
    });
  });
});
