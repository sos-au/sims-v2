import type { ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  TourEoiCoverage,
  TourEoiSevadarList,
  TourEoiStatus,
} from "@/lib/api-types";
import type { TourEoiSevadarParams } from "@/lib/tour-eoi-api";
import { setDisplayTimeZone } from "@/lib/utils";
import TourEoiPage from "./page";

const useTourEoiSevadars = vi.fn();
const useTourEoiCoverage = vi.fn();
const refreshMutate = vi.fn();
const useRefreshTourEoi = vi.fn();
const useCurrentUser = vi.fn();
const useTourHosts = vi.fn();
vi.mock("@/lib/tour-allocation-api", () => ({
  useTourHosts: (scope: string) => useTourHosts(scope),
}));

vi.mock("@/lib/tour-eoi-api", () => ({
  useTourEoiSevadars: (params: TourEoiSevadarParams) =>
    useTourEoiSevadars(params),
  useTourEoiCoverage: (params: { enabled?: boolean }) =>
    useTourEoiCoverage(params),
  useRefreshTourEoi: () => useRefreshTourEoi(),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => useCurrentUser(),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centres: [{ id: "mel", name: "Melbourne", timezone: "Australia/Perth" }],
  }),
}));

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: {
    href: string;
    children: ReactNode;
  }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const centre = { id: "mel", name: "Melbourne" };

const okStatus: TourEoiStatus = {
  configured: true,
  enabled: true,
  interval_minutes: 180,
  running: false,
  last_run: {
    id: "run-1",
    trigger: "SCHEDULED",
    status: "SUCCEEDED",
    started_at: "2026-10-18T03:00:00Z",
    finished_at: "2026-10-18T03:00:05Z",
    fetched: 3,
    created: 1,
    updated: 1,
    removed: 0,
    warning: null,
    error: null,
  },
  last_success_at: "2026-10-18T03:00:00Z",
  consecutive_failures: 0,
  stale: false,
  next_due_at: "2026-10-18T06:00:00Z",
};

const listData: TourEoiSevadarList = {
  centre,
  status: okStatus,
  total: 4,
  counts: { all: 4, submitted: 3, not_submitted: 1 },
  attendance_day: "all",
  attendance_period: "12m",
  attendance_from: "2025-11-16",
  attendance_to: null,
  last_tour_areas: ["Parking"],
  questions: [
    {
      id: "q1",
      prompt: "Can you do night shifts?",
      question_type: "yes_no",
      options: [],
      position: 1,
      active: true,
    },
    {
      id: "q2",
      prompt: "Preferred area",
      question_type: "single_select",
      options: ["Kitchen", "Parking"],
      position: 2,
      active: true,
    },
    {
      id: "q3",
      prompt: "Retired question",
      question_type: "short_text",
      options: [],
      position: 3,
      active: false,
    },
  ],
  items: [
    {
      key: "sev-1",
      sevadar_id: "sev-1",
      legacy_sevadar_id: 1234,
      display_name: "Asha Patel",
      gender: "F",
      age: 34,
      eligible: true,
      sevadar_status: "Active",
      attendance_12m: 12,
      existing_seva: [
        {
          category: "Satsang",
          area: "Hall",
          sub_area: "Stage",
          role: "HEAD_SEVADAR",
        },
      ],
      last_tour_seva: {
        event: "Master Tour Melbourne 2024",
        year: 2024,
        category: "Satsang",
        area: "Parking",
        sub_area: "Parking",
        role: "SEVADAR",
      },
      submission: {
        id: "sub-1",
        external_reference_id: "1234",
        initials: "AP",
        match_status: "MATCHED",
        access_active: true,
        availability: "partial",
        unavailable_dates: ["2027-03-01"],
        // tour-eoi stamps updated_at just after submitted_at: not an edit.
        remote_submitted_at: "2026-10-10T01:00:00Z",
        remote_updated_at: "2026-10-10T01:00:30Z",
        answers: [
          { question_id: "q1", value: false },
          { question_id: "q-gone", value: "Legacy answer" },
        ],
      },
    },
    {
      key: "sev-2",
      sevadar_id: "sev-2",
      legacy_sevadar_id: 2000,
      display_name: "Bob Singh",
      gender: "M",
      age: 61,
      eligible: true,
      sevadar_status: "Active",
      attendance_12m: 1,
      existing_seva: [],
      last_tour_seva: null,
      submission: null,
    },
    {
      key: "eoi:sub-3",
      sevadar_id: "sev-9",
      legacy_sevadar_id: 3000,
      display_name: "Chandra Rao",
      gender: null,
      age: null,
      eligible: false,
      sevadar_status: "On Break",
      attendance_12m: 3,
      existing_seva: [],
      last_tour_seva: null,
      submission: {
        id: "sub-3",
        external_reference_id: "3000",
        initials: "CX",
        match_status: "CHECK_INITIALS",
        access_active: false,
        availability: null,
        unavailable_dates: null,
        remote_submitted_at: "2026-10-01T00:00:00Z",
        remote_updated_at: "2026-10-03T00:00:00Z",
        answers: null,
      },
    },
    {
      key: "eoi:sub-4",
      sevadar_id: null,
      legacy_sevadar_id: 4321,
      display_name: null,
      gender: null,
      age: null,
      eligible: false,
      sevadar_status: null,
      attendance_12m: null,
      existing_seva: null,
      last_tour_seva: null,
      submission: {
        id: "sub-4",
        external_reference_id: "4321",
        initials: "ZZ",
        match_status: "NOT_FOUND",
        access_active: true,
        availability: "yes",
        unavailable_dates: [],
        remote_submitted_at: "2026-10-05T00:00:00Z",
        remote_updated_at: "2026-10-05T00:00:00Z",
        answers: [],
      },
    },
  ],
};

const coverageData: TourEoiCoverage = {
  centre,
  status: okStatus,
  categories: ["Satsang", "Property"],
  areas: [
    { category: "Satsang", area: "Hall" },
    { category: "Property", area: "Gardens" },
  ],
  sub_areas: [
    { category: "Satsang", area: "Hall", sub_area: "Stage" },
    { category: "Satsang", area: "Hall", sub_area: "Sound desk" },
  ],
  satsang_areas: [
    { area: "Hall", total: 4, submitted: 3, missing: 1 },
    { area: "Library", total: 2, submitted: 2, missing: 0 },
  ],
};

const listRefetch = vi.fn();
const coverageRefetch = vi.fn();

function listResult(overrides: Record<string, unknown> = {}) {
  return {
    data: listData,
    isLoading: false,
    isFetching: false,
    isError: false,
    isPlaceholderData: false,
    error: null,
    refetch: listRefetch,
    ...overrides,
  };
}

function signedIn(permissions: string[], roles: string[] = ["NATIONAL_ADMIN"]) {
  const has = (perm: string | string[]) =>
    (Array.isArray(perm) ? perm : [perm]).some((p) => permissions.includes(p));
  const hasRole = (role: string | string[]) =>
    (Array.isArray(role) ? role : [role]).some((r) => roles.includes(r));
  useCurrentUser.mockReturnValue({
    user: {
      roles,
      permissions,
      permissions_by_centre: roles.includes("TOUR_COORDINATOR")
        ? { syd: permissions }
        : {},
      is_national: roles.includes("NATIONAL_ADMIN"),
      national_permissions: permissions,
    },
    can: has,
    isTourOnly: roles.length === 1 && roles[0] === "TOUR_COORDINATOR",
    canInCentre: has,
    hasRole,
    isLoading: false,
  });
}

function lastParams(): TourEoiSevadarParams {
  return useTourEoiSevadars.mock.calls.at(-1)?.[0] as TourEoiSevadarParams;
}

function countLine() {
  const line = document.querySelector('[aria-live="polite"]');
  if (!line) throw new Error("no count line");
  return line;
}

function rowFor(name: string) {
  const row = screen.getByText(name).closest("tr");
  if (!row) throw new Error(`no row for ${name}`);
  return row;
}

beforeEach(() => {
  setDisplayTimeZone("Australia/Melbourne");
  useTourEoiSevadars.mockReset().mockReturnValue(listResult());
  useTourEoiCoverage.mockReset().mockReturnValue({
    data: coverageData,
    isLoading: false,
    isError: false,
    refetch: coverageRefetch,
  });
  refreshMutate.mockReset();
  useRefreshTourEoi
    .mockReset()
    .mockReturnValue({ mutate: refreshMutate, isPending: false });
  listRefetch.mockReset();
  coverageRefetch.mockReset();
  signedIn(["tour_eoi.read", "tour_eoi.sync", "sevadar.read"]);
});

afterEach(() => {
  cleanup();
  setDisplayTimeZone(null);
});

describe("TourEoiPage", () => {
  it.each([
    { data: [], isError: false },
    { data: undefined, isError: true },
  ])(
    "preserves a mixed-role reader's default report when hosts are unavailable (%o)",
    (hosts) => {
      signedIn(
        ["tour_eoi.read", "tour_eoi.allocate", "sevadar.read"],
        ["NATIONAL_VIEWER", "TOUR_COORDINATOR"],
      );
      useTourHosts.mockReturnValue(hosts);
      render(<TourEoiPage />);
      expect(
        screen.getByRole("heading", { name: "Melbourne tour EOIs" }),
      ).toBeVisible();
      expect(lastParams().host).toBeUndefined();
      expect(screen.queryByLabelText("Tour host")).not.toBeInTheDocument();
    },
  );

  it.each([
    { data: [], isError: false },
    { data: undefined, isError: true },
  ])(
    "does not request any report for a tour-only reader without confirmed hosts (%o)",
    (hosts) => {
      signedIn(["tour_eoi.read", "tour_eoi.allocate"], ["TOUR_COORDINATOR"]);
      useTourHosts.mockReturnValue(hosts);
      render(<TourEoiPage />);
      expect(useTourEoiSevadars).not.toHaveBeenCalled();
      expect(useTourEoiCoverage).not.toHaveBeenCalled();
    },
  );

  it("switches the report and coverage together without retaining another host's applicants", async () => {
    signedIn(["tour_eoi.read", "tour_eoi.allocate"], ["TOUR_COORDINATOR"]);
    useTourHosts.mockReturnValue({ data: ["perth", "sydney"] });
    useTourEoiCoverage.mockReturnValue({ data: undefined });
    useTourEoiSevadars.mockImplementation(({ host }) =>
      host === "sydney"
        ? listResult({ data: undefined, isLoading: true })
        : listResult(),
    );
    render(<TourEoiPage />);
    expect(lastParams().host).toBe("perth");
    expect(screen.getByText("Asha Patel")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Asha Patel" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Refresh now/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Feed settings" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Not submitted/ })).toBeNull();
    expect(screen.queryByRole("option", { name: "Melbourne" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Tour host"), "sydney");
    expect(lastParams().host).toBe("sydney");
    expect(useTourEoiCoverage).toHaveBeenLastCalledWith(
      expect.objectContaining({ host: "sydney" }),
    );
    expect(screen.queryByText("Asha Patel")).toBeNull();
    expect(
      screen.getByRole("heading", { name: "Sydney tour EOIs" }),
    ).toBeVisible();
  });
  it("links to feed settings for national admins but not centre operators", () => {
    const view = render(<TourEoiPage />);
    expect(screen.getByRole("link", { name: "Feed settings" })).toHaveAttribute(
      "href",
      "/settings/tour-eoi",
    );
    signedIn(["tour_eoi.read", "tour_eoi.sync"], ["CENTRE_ADMIN"]);
    view.rerender(<TourEoiPage />);
    expect(
      screen.queryByRole("link", { name: "Feed settings" }),
    ).not.toBeInTheDocument();
  });
  it("links to allocation only for national tour planners", () => {
    signedIn(["tour_eoi.read", "tour_eoi.allocate", "tour.manage"]);
    const view = render(<TourEoiPage />);
    expect(
      screen.getByRole("link", { name: "Allocate tour seva" }),
    ).toHaveAttribute("href", "/tour-eoi/allocation");
    signedIn(
      ["tour_eoi.read", "tour_eoi.allocate", "tour.manage"],
      ["CENTRE_ADMIN"],
    );
    view.rerender(<TourEoiPage />);
    expect(
      screen.queryByRole("link", { name: "Allocate tour seva" }),
    ).toBeNull();
  });
  it("blocks users without tour_eoi.read and skips the requests", () => {
    signedIn([]);
    render(<TourEoiPage />);

    expect(
      screen.getByRole("heading", { name: "Not authorized", level: 1 }),
    ).toBeVisible();
    expect(screen.getByText("tour_eoi.read")).toBeVisible();
    expect(lastParams().enabled).toBe(false);
    expect(useTourEoiCoverage).toHaveBeenLastCalledWith(
      expect.objectContaining({ enabled: false }),
    );
  });

  it("shows the page for centre-level roles with tour_eoi.read", () => {
    signedIn(["tour_eoi.read", "tour_eoi.sync"], ["CENTRE_ADMIN"]);
    render(<TourEoiPage />);

    expect(lastParams().enabled).toBe(true);
    expect(useTourEoiCoverage).toHaveBeenLastCalledWith(
      expect.objectContaining({ enabled: true }),
    );
  });

  it("shows the sync status line and refreshes for tour_eoi.sync holders", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    expect(
      screen.getByRole("heading", { name: "Melbourne tour EOIs", level: 1 }),
    ).toBeVisible();
    expect(screen.getByText("Melbourne · Tour EOIs")).toBeVisible();
    expect(screen.getByText("Up to date")).toBeVisible();
    expect(
      screen.getByText(
        /Last synced 18 Oct 2026, 02:00 pm · Auto-sync every 3 hours/,
      ),
    ).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Refresh now" }));
    expect(refreshMutate).toHaveBeenCalledTimes(1);
  });

  it("hides Refresh now without tour_eoi.sync and disables it when unconfigured", () => {
    signedIn(["tour_eoi.read"]);
    const { unmount } = render(<TourEoiPage />);
    expect(
      screen.queryByRole("button", { name: "Refresh now" }),
    ).not.toBeInTheDocument();
    unmount();

    signedIn(["tour_eoi.read", "tour_eoi.sync"]);
    useTourEoiSevadars.mockReturnValue(
      listResult({
        data: {
          ...listData,
          status: { ...okStatus, configured: false, last_run: null },
        },
      }),
    );
    render(<TourEoiPage />);
    const button = screen.getByRole("button", { name: "Refresh now" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Tour EOI sync is not configured");
    expect(screen.getByText("Not configured")).toBeVisible();
    expect(screen.getByText(/Auto-sync off/)).toBeVisible();
  });

  it("shows the refreshing state while a sync runs", () => {
    useRefreshTourEoi.mockReturnValue({
      mutate: refreshMutate,
      isPending: true,
    });
    render(<TourEoiPage />);
    expect(screen.getByRole("button", { name: "Refreshing…" })).toBeDisabled();
  });

  it("warns about stale data and the last failed attempt", () => {
    const failed: TourEoiStatus = {
      ...okStatus,
      stale: true,
      consecutive_failures: 3,
      last_run: {
        ...okStatus.last_run!,
        trigger: "MANUAL",
        status: "FAILED",
        error: "Tour EOI service unreachable",
        warning: "Feed shrank by half",
      },
    };
    useTourEoiSevadars.mockReturnValue(
      listResult({ data: { ...listData, status: failed } }),
    );
    render(<TourEoiPage />);

    expect(screen.getByText("Failed")).toBeVisible();
    expect(
      screen.getByText(
        /Data may be out of date — last successful sync 18 Oct 2026/,
      ),
    ).toBeVisible();
    expect(
      screen.getByText(
        /Last attempt \(manual, .*\) failed — 3 failures in a row/,
      ),
    ).toBeVisible();
    expect(screen.getByText("Tour EOI service unreachable")).toBeVisible();
    expect(screen.getByText("Feed shrank by half")).toBeVisible();
  });

  it("renders each row's SIMS details and EOI", () => {
    render(<TourEoiPage />);

    expect(countLine()).toHaveTextContent(
      "4 sevadars · 3 submitted · 1 not submitted",
    );
    expect(
      screen.getByRole("button", { name: /^Submitted\s?3$/, pressed: false }),
    ).toBeVisible();

    const asha = rowFor("Asha Patel");
    expect(
      within(asha).getByRole("link", { name: "Asha Patel" }),
    ).toHaveAttribute("href", "/sevadars/sev-1");
    expect(within(asha).getByText("(34, F)")).toBeVisible();
    expect(within(asha).getByText("AP")).toBeVisible();
    expect(within(asha).getByText("ID 1234")).toBeVisible();
    expect(within(asha).getByText("10 Oct 2026")).toBeVisible();
    expect(within(asha).queryByText(/edited/)).not.toBeInTheDocument();
    expect(within(asha).getByText("2027-03-01")).toBeVisible();
    expect(within(asha).getByText("days")).toBeVisible();
    expect(within(asha).getByText("Satsang · Stage")).toBeVisible();
    expect(within(asha).getByText("Head Sevadar")).toBeVisible();
    expect(within(asha).getByText("2024 tour")).toBeVisible();

    const bob = rowFor("Bob Singh");
    expect(within(bob).getByText("(61, M)")).toBeVisible();
    expect(within(bob).getByText("Not submitted")).toBeVisible();
    expect(within(bob).getByText("day")).toBeVisible();
    expect(within(bob).getAllByText("None")).toHaveLength(2);

    const chandra = rowFor("Chandra Rao");
    expect(within(chandra).getByText(/01 Oct 2026 · edited/)).toBeVisible();
    expect(within(chandra).getByText("Check initials")).toBeVisible();
    expect(within(chandra).getByText("Access removed")).toBeVisible();
    expect(within(chandra).getByText("Not recorded")).toBeVisible();
    expect(
      within(chandra).getByText("Sevadar is on break in SIMS"),
    ).toBeVisible();

    const hidden = rowFor("ZZ");
    expect(within(hidden).getByText("ID 4321")).toBeVisible();
    expect(within(hidden).getByText("Not in SIMS")).toBeVisible();
    expect(within(hidden).getByText(/All dates/)).toBeVisible();
    expect(
      within(hidden).getByText("Not linked to a SIMS sevadar you can see"),
    ).toBeVisible();
  });

  it("shows each recorded 2025 and 2026 Tour Seva assignment", () => {
    const sevadar = listData.items[0];
    const history = [
      {
        id: "a",
        event: "Master Tour 2026",
        year: 2026,
        area: "Transport",
        role: "SEVADAR",
        start_date: "2026-04-05",
        end_date: "2026-04-06",
      },
      {
        id: "b",
        event: "Master Tour 2026",
        year: 2026,
        area: "Meals",
        role: "SEVADAR",
      },
      {
        id: "c",
        event: "Master Tour 2025",
        year: 2025,
        area: "Reception",
        role: "SEVADAR",
      },
    ];
    useTourEoiSevadars.mockReturnValue(
      listResult({
        data: {
          ...listData,
          items: [{ ...sevadar, tour_seva_history: history }],
        },
      }),
    );
    render(<TourEoiPage />);
    const row = within(rowFor("Asha Patel"));
    expect(row.getByText("Transport")).toBeVisible();
    expect(row.getByText("Meals")).toBeVisible();
    expect(row.getByText("Reception")).toBeVisible();
    expect(row.getByText(/05 Apr 2026 – 06 Apr 2026/)).toBeVisible();
    expect(row.getByText(/2025 tour/)).toBeVisible();
  });

  it("expands a row to show answers in form order", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    await user.click(
      within(rowFor("Asha Patel")).getByRole("button", {
        name: "Show EOI answers",
      }),
    );

    expect(screen.getByText("Can you do night shifts?")).toBeVisible();
    expect(screen.getByText("No")).toBeVisible();
    expect(screen.getByText("Preferred area")).toBeVisible();
    expect(screen.getByText("No answer")).toBeVisible();
    expect(screen.queryByText("Retired question")).not.toBeInTheDocument();
    expect(screen.getByText("Removed question")).toBeVisible();
    expect(screen.getByText("Legacy answer")).toBeVisible();
    expect(screen.getByRole("link", { name: /View sevadar/ })).toHaveAttribute(
      "href",
      "/sevadars/sev-1",
    );
    expect(screen.queryByText(/· updated/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Hide EOI answers" }));
    expect(
      screen.queryByText("Can you do night shifts?"),
    ).not.toBeInTheDocument();

    // Clicking the row itself toggles too; unsynced answers say so.
    await user.click(screen.getByText("Sevadar is on break in SIMS"));
    expect(
      screen.getByText(
        "Answers will appear here after the next sync from the tour EOI system.",
      ),
    ).toBeVisible();
    expect(screen.getByText(/· updated 03 Oct 2026/)).toBeVisible();

    await user.click(screen.getByText("Bob Singh").closest("td")!);
    expect(screen.getByText("No EOI submitted yet.")).toBeVisible();
  });

  it("sends the EOI, gender, age, sort and answer filters", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    await user.click(screen.getByRole("button", { name: /^Not submitted/ }));
    expect(lastParams().eoi).toBe("not_submitted");

    const gender = screen.getByLabelText("Gender");
    expect(
      within(gender)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["All", "Female", "Male"]);
    await user.selectOptions(gender, "F");
    await user.selectOptions(screen.getByLabelText("Age"), "over_70");
    await user.selectOptions(screen.getByLabelText("Sort"), "attendance");
    await user.selectOptions(screen.getByLabelText("Match"), "CHECK_INITIALS");
    await user.selectOptions(screen.getByLabelText("Availability"), "unknown");
    await user.selectOptions(screen.getByLabelText("Last tour seva"), "none");

    await user.click(screen.getByRole("button", { name: /^EOI answers/ }));
    // Retired questions are not offered as filters.
    expect(screen.queryByLabelText("Retired question")).not.toBeInTheDocument();
    await user.selectOptions(
      screen.getByLabelText("Preferred area"),
      "option:Kitchen",
    );
    await user.selectOptions(
      screen.getByLabelText("Can you do night shifts?"),
      "yes",
    );

    expect(lastParams()).toMatchObject({
      eoi: "not_submitted",
      gender: "F",
      ageBand: "over_70",
      sort: "attendance",
      matchStatus: "CHECK_INITIALS",
      availability: "unknown",
      lastTour: "none",
      answers: ["q1:yes", "q2:option:Kitchen"],
    });
    expect(
      screen.getByRole("button", { name: /EOI answers \(2\)/ }),
    ).toBeVisible();
    expect(countLine()).toHaveTextContent("4 sevadars match these filters");

    await user.click(
      screen.getAllByRole("button", { name: "Clear filters" })[0],
    );
    expect(lastParams()).toMatchObject({
      eoi: "all",
      gender: undefined,
      answers: [],
    });
    expect(lastParams()).not.toHaveProperty("ageBand");
  });

  it("pages 100 people at a time and returns to the first page whenever a filter changes", async () => {
    const user = userEvent.setup();
    useTourEoiSevadars.mockReturnValue(
      listResult({ data: { ...listData, total: 120 } }),
    );
    render(<TourEoiPage />);
    expect(lastParams()).toMatchObject({ offset: 0, limit: 100 });

    await user.click(screen.getAllByRole("button", { name: "Next" })[0]);
    expect(lastParams()).toMatchObject({ offset: 100, limit: 100 });
    expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeDisabled();

    await user.selectOptions(screen.getByLabelText("Gender"), "F");
    expect(lastParams()).toMatchObject({ gender: "F", offset: 0 });

    // Paging keeps the filters; the next filter change resets again.
    await user.click(screen.getAllByRole("button", { name: "Next" })[0]);
    expect(lastParams()).toMatchObject({ gender: "F", offset: 100 });

    await user.click(screen.getByRole("button", { name: /^Not submitted/ }));
    expect(lastParams()).toMatchObject({
      eoi: "not_submitted",
      gender: "F",
      offset: 0,
    });
  });

  it("filters Area only once a seva category is chosen", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    const area = screen.getByLabelText("Area");
    expect(area).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Seva"), "Satsang");
    expect(screen.getByLabelText("Area")).toBeEnabled();
    expect(
      within(screen.getByLabelText("Area"))
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["All Satsang areas", "Hall"]);
    await user.selectOptions(screen.getByLabelText("Area"), "Hall");
    expect(lastParams()).toMatchObject({
      sevaCategory: "Satsang",
      sevaArea: "Hall",
    });

    // Switching category clears the area.
    await user.selectOptions(screen.getByLabelText("Seva"), "Property");
    expect(lastParams()).toMatchObject({
      sevaCategory: "Property",
      sevaArea: undefined,
    });
  });

  it("filters Sub area only once an area is chosen and clears it with the area", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    expect(screen.getByLabelText("Sub area")).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Seva"), "Satsang");
    expect(screen.getByLabelText("Sub area")).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Area"), "Hall");
    expect(
      within(screen.getByLabelText("Sub area"))
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["All Hall sub areas", "Stage", "Sound desk"]);
    await user.selectOptions(screen.getByLabelText("Sub area"), "Stage");
    expect(lastParams()).toMatchObject({
      sevaArea: "Hall",
      sevaSubArea: "Stage",
    });

    // Changing the area clears the sub area.
    await user.selectOptions(screen.getByLabelText("Area"), "");
    expect(lastParams()).toMatchObject({ sevaSubArea: undefined });
  });

  it("offers the attendance periods and sends the chosen one", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    const period = screen.getByLabelText("Attendance");
    expect(
      within(period)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Last 12 months", "Last 6 months", "Last 1 month", "Custom"]);
    expect(lastParams()).toMatchObject({ attendancePeriod: "12m" });

    await user.selectOptions(period, "6m");
    expect(lastParams()).toMatchObject({ attendancePeriod: "6m" });
    expect(lastParams()).not.toHaveProperty("attendanceFrom");
    await user.selectOptions(period, "1m");
    expect(lastParams()).toMatchObject({ attendancePeriod: "1m" });
    expect(screen.queryByLabelText("Attendance from date")).toBeNull();
  });

  it("applies a custom attendance range only once both dates are set", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    await user.selectOptions(screen.getByLabelText("Attendance"), "custom");
    // Nothing is sent until the range is complete.
    expect(lastParams()).toMatchObject({ attendancePeriod: "12m" });
    fireEvent.change(screen.getByLabelText("Attendance from date"), {
      target: { value: "2026-03-01" },
    });
    expect(lastParams()).toMatchObject({ attendancePeriod: "12m" });
    fireEvent.change(screen.getByLabelText("Attendance to date"), {
      target: { value: "2026-01-15" },
    });
    // A reversed range is put in order.
    expect(lastParams()).toMatchObject({
      attendancePeriod: "custom",
      attendanceFrom: "2026-01-15",
      attendanceTo: "2026-03-01",
    });

    await user.click(
      screen.getAllByRole("button", { name: "Clear filters" })[0],
    );
    expect(lastParams()).toMatchObject({ attendancePeriod: "12m" });
    expect(screen.queryByLabelText("Attendance from date")).toBeNull();
  });

  it("shows the counted window in the attendance column header", () => {
    useTourEoiSevadars.mockReturnValue(
      listResult({
        data: {
          ...listData,
          attendance_period: "custom",
          attendance_from: "2026-01-15",
          attendance_to: "2026-03-01",
        },
      }),
    );
    render(<TourEoiPage />);
    expect(
      screen.getByRole("columnheader", { name: /Attendance \(.*2026.*\)/ }),
    ).toBeVisible();
  });

  it("offers the age bands and a custom range", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    const age = screen.getByLabelText("Age");
    expect(
      within(age)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual([
      "All",
      "Under 18",
      "18–40",
      "41–50",
      "51–60",
      "61–70",
      "Over 70",
      "Custom",
    ]);
    await user.selectOptions(age, "50_60");
    expect(lastParams()).toMatchObject({ ageBand: "50_60" });
    expect(screen.queryByLabelText("Age from")).toBeNull();

    await user.selectOptions(age, "custom");
    // No bound typed yet: nothing is filtered.
    expect(lastParams()).not.toHaveProperty("ageBand");
    await user.type(screen.getByLabelText("Age from"), "30");
    await waitFor(() =>
      expect(lastParams()).toMatchObject({
        ageBand: "custom",
        ageMin: 30,
      }),
    );
    expect(lastParams()).not.toHaveProperty("ageMax");
    // A reversed pair is put in order.
    await user.type(screen.getByLabelText("Age to"), "20");
    await waitFor(() =>
      expect(lastParams()).toMatchObject({ ageMin: 20, ageMax: 30 }),
    );

    // Leaving custom drops the typed bounds.
    await user.selectOptions(age, "over_70");
    expect(lastParams()).toMatchObject({ ageBand: "over_70" });
    expect(lastParams()).not.toHaveProperty("ageMin");
    expect(lastParams()).not.toHaveProperty("ageMax");
  });

  it("debounces search and attendance bounds, including 'between' with one box", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    await user.type(
      screen.getByPlaceholderText("Search name, initials or ID…"),
      "asha",
    );
    await waitFor(() => expect(lastParams().search).toBe("asha"));

    await user.selectOptions(screen.getByLabelText("Days"), "sunday");
    await user.selectOptions(screen.getByDisplayValue("Any count"), "between");
    expect(screen.getByText("Sundays", { selector: "span" })).toBeVisible();
    await user.type(screen.getByLabelText("Attendance upper count"), "5");
    await waitFor(() =>
      expect(lastParams()).toMatchObject({
        attendanceDay: "sunday",
        attendanceMin: 0,
        attendanceMax: 5,
      }),
    );

    // "Less than 0" matches nobody: sent as an empty range.
    await user.selectOptions(screen.getByDisplayValue("Between"), "lt");
    await user.type(screen.getByLabelText("Attendance count"), "0");
    await waitFor(() =>
      expect(lastParams()).toMatchObject({
        attendanceMin: 1,
        attendanceMax: 0,
      }),
    );
  });

  it("breaks EOIs down by Satsang area and opens an area in the list", async () => {
    const user = userEvent.setup();
    render(<TourEoiPage />);

    await user.click(screen.getByRole("tab", { name: "By area" }));
    expect(
      screen.getByRole("heading", { name: "Satsang EOI breakdown" }),
    ).toBeVisible();
    const hall = screen.getByText("Hall").closest("tr")!;
    expect(within(hall).getByText("3 of 4")).toBeVisible();
    expect(within(hall).getByText("75%")).toBeVisible();
    const library = screen.getByText("Library").closest("tr")!;
    expect(
      within(library).getByRole("button", { name: /View missing/ }),
    ).toBeDisabled();

    await user.click(
      within(hall).getByRole("button", { name: /View missing/ }),
    );
    expect(screen.getByRole("tab", { name: "Sevadars" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(lastParams()).toMatchObject({
      eoi: "not_submitted",
      sevaCategory: "Satsang",
      sevaArea: "Hall",
    });
  });

  it("shows the area breakdown's loading, error and empty states", async () => {
    const user = userEvent.setup();
    useTourEoiCoverage.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      refetch: coverageRefetch,
    });
    const { unmount } = render(<TourEoiPage />);
    await user.click(screen.getByRole("tab", { name: "By area" }));
    expect(
      screen.getByText("Could not load the Satsang area breakdown."),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(coverageRefetch).toHaveBeenCalled();
    unmount();

    useTourEoiCoverage.mockReturnValue({
      data: { ...coverageData, satsang_areas: [] },
      isLoading: false,
      isError: false,
      refetch: coverageRefetch,
    });
    const second = render(<TourEoiPage />);
    await user.click(screen.getByRole("tab", { name: "By area" }));
    expect(
      screen.getByText(
        "No active Satsang area assignments were found for Melbourne.",
      ),
    ).toBeVisible();
    second.unmount();

    useTourEoiCoverage.mockReturnValue({
      data: {
        ...coverageData,
        status: { ...okStatus, last_success_at: null },
      },
      isLoading: false,
      isError: false,
      refetch: coverageRefetch,
    });
    render(<TourEoiPage />);
    await user.click(screen.getByRole("tab", { name: "By area" }));
    expect(
      screen.getByText(
        "Run the first successful Tour EOI sync to calculate submission coverage.",
      ),
    ).toBeVisible();
  });

  it("explains a missing EOI centre permission", () => {
    useTourEoiSevadars.mockReturnValue(
      listResult({
        data: undefined,
        isError: true,
        error: { response: { status: 403 } },
      }),
    );
    useTourEoiCoverage.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      refetch: coverageRefetch,
    });
    render(<TourEoiPage />);

    expect(
      screen.getByRole("heading", { name: "No access to Melbourne" }),
    ).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("offers a retry when the list fails to load", async () => {
    const user = userEvent.setup();
    useTourEoiSevadars.mockReturnValue(
      listResult({
        data: undefined,
        isError: true,
        error: { response: { status: 500 } },
      }),
    );
    render(<TourEoiPage />);

    expect(screen.getByText("Could not load sevadars")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(listRefetch).toHaveBeenCalled();
  });

  it("shows loading, never-synced and empty states", () => {
    useTourEoiSevadars.mockReturnValue(
      listResult({ data: undefined, isLoading: true, isFetching: true }),
    );
    const { unmount } = render(<TourEoiPage />);
    expect(screen.getByText("Loading sevadars…")).toBeVisible();
    unmount();

    useTourEoiSevadars.mockReturnValue(
      listResult({
        data: {
          ...listData,
          status: { ...okStatus, last_run: null, last_success_at: null },
          total: 0,
          counts: { all: 0, submitted: 0, not_submitted: 0 },
          items: [],
        },
      }),
    );
    render(<TourEoiPage />);
    expect(screen.getByText("Never synced")).toBeVisible();
    expect(
      screen.getByText(
        "No successful sync yet — until one runs, every sevadar shows as not submitted.",
      ),
    ).toBeVisible();
    expect(screen.getByText("No sevadars")).toBeVisible();
    expect(
      screen.getByText(
        "There are no active Melbourne sevadars or EOIs to show.",
      ),
    ).toBeVisible();
  });
});
