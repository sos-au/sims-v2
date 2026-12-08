import type { ReactNode } from "react";
import { downloadAllocationSpreadsheet } from "./allocation-spreadsheet-api";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor, cleanup } from "@testing-library/react";
import { vi, expect, it, afterEach } from "vitest";
import {
  useAllocationDemandPeople,
  useAllocationReport,
} from "./allocation-api";
import {
  type AllocationAttendanceWindow,
  useStartedTourAllocations,
  useTourAllocation,
  useTourAllocationSetup,
  useChangeTourAllocation,
} from "./tour-allocation-api";
import {
  useAllocationGuest,
  useAllocationGuests,
  useMatchAllocationGuest,
  useGuestMatchOptions,
} from "./tour-allocation-guests-api";

const http = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ default: http }));
const reader = vi.hoisted(() => ({
  id: "planner",
  is_national: true,
  roles: ["NATIONAL_ADMIN"],
  national_permissions: [
    "tour_eoi.read",
    "tour_eoi.allocate",
    "tour.manage",
    "reports.allocation.read",
  ],
  permissions_by_centre: {},
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ user: reader }),
}));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  reader.national_permissions = [
    "tour_eoi.read",
    "tour_eoi.allocate",
    "tour.manage",
    "reports.allocation.read",
  ];
});
function provider() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  };
}
it("saves the selected event's availability bundle as a ZIP, never as a workbook", async () => {
  const bundle = new Blob(["synthetic archive"], { type: "application/zip" });
  http.get.mockResolvedValueOnce({ data: bundle });
  const createObjectURL = vi.fn().mockReturnValue("blob:synthetic-bundle");
  const revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = createObjectURL;
      static revokeObjectURL = revokeObjectURL;
    },
  );
  let downloadName: string | undefined;
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(function (this: HTMLAnchorElement) {
      downloadName = this.download;
    });
  vi.useFakeTimers();
  try {
    const signal = new AbortController().signal;
    await downloadAllocationSpreadsheet("melbourne", "example-event", signal);
    expect(http.get).toHaveBeenCalledExactlyOnceWith(
      "/api/v1/tour-eoi/allocation/melbourne/example-event/spreadsheet",
      expect.objectContaining({ responseType: "blob", signal }),
    );
    expect(createObjectURL).toHaveBeenCalledWith(bundle);
    expect(downloadName).toBe("melbourne-allocations.zip");
    vi.runAllTimers();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:synthetic-bundle");
  } finally {
    click.mockRestore();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});
it("requests the exact demand's list and does not reuse names after permissions change", async () => {
  const list = {
    allocation_source: "operational_seva",
    people: [{ display_name: "Example Person", role: null, centre_name: null }],
    restricted_count: 0,
  };
  reader.national_permissions = ["reports.allocation.read", "sevadar.read"];
  http.get
    .mockResolvedValueOnce({ data: list })
    .mockReturnValueOnce(new Promise(() => {}));
  const { result, rerender } = renderHook(
    () => useAllocationDemandPeople("demand-2", "operational_seva"),
    { wrapper: provider() },
  );
  await waitFor(() => expect(result.current.data).toEqual(list));
  expect(http.get).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/reports/allocation/demands/demand-2/people",
    expect.objectContaining({ signal: expect.anything() }),
  );
  reader.national_permissions = ["reports.allocation.read"];
  rerender();
  expect(result.current.data).toBeUndefined();
  await waitFor(() => expect(http.get).toHaveBeenCalledTimes(2));
});
it("loads just the saved event summaries and refreshes them after a placement changes", async () => {
  const event = {
    host: "perth",
    event_id: "e1",
    event_name: "Perth tour",
    area_count: 2,
    placement_count: 0,
  };
  const endpoint = "/api/v1/tour-eoi/allocation/started";
  http.get
    .mockResolvedValueOnce({ data: [event] })
    .mockResolvedValueOnce({ data: [{ ...event, placement_count: 1 }] });
  const { result } = renderHook(
    () => ({
      list: useStartedTourAllocations(),
      change: useChangeTourAllocation("perth", "e1"),
    }),
    { wrapper: provider() },
  );
  await waitFor(() => expect(result.current.list.data).toEqual([event]));
  expect(http.get).toHaveBeenCalledExactlyOnceWith(
    endpoint,
    expect.objectContaining({ signal: expect.anything() }),
  );
  await result.current.change.mutateAsync({
    action: "create",
    body: {
      submission_id: "person",
      target_id: "area",
      notes: "",
      role: "SEVADAR",
    },
  });
  await waitFor(() =>
    expect(result.current.list.data?.[0].placement_count).toBe(1),
  );
  expect(http.get).toHaveBeenCalledTimes(2);
});
it("loads event choices only after a host is chosen and never fetches its people", async () => {
  http.get.mockResolvedValue({ data: { events: [] } });
  const { result, rerender } = renderHook(
    ({ host }: { host: "" | "sydney" }) => useTourAllocationSetup(host),
    {
      wrapper: provider(),
      initialProps: { host: "" } as { host: "" | "sydney" },
    },
  );
  expect(http.get).not.toHaveBeenCalled();
  rerender({ host: "sydney" });
  await waitFor(() => expect(result.current.data?.events).toEqual([]));
  expect(http.get).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/tour-eoi/allocation/sydney/setup",
    expect.objectContaining({ signal: expect.anything() }),
  );
});
it("keys and fetches the workspace by host and event, without retaining the previous roster", async () => {
  http.get
    .mockResolvedValueOnce({ data: { event_id: "e1" } })
    .mockReturnValueOnce(new Promise(() => {}));
  const { result, rerender } = renderHook(
    ({ host }: { host: "sydney" | "perth" }) =>
      useTourAllocation(host, host === "sydney" ? "e1" : "e2"),
    {
      wrapper: provider(),
      initialProps: { host: "sydney" } as { host: "sydney" | "perth" },
    },
  );
  await waitFor(() => expect(result.current.data?.event_id).toBe("e1"));
  rerender({ host: "perth" });
  expect(result.current.data).toBeUndefined();
  expect(http.get).toHaveBeenLastCalledWith(
    "/api/v1/tour-eoi/allocation/perth",
    expect.objectContaining({ params: { event_id: "e2" } }),
  );
});
it("fetches each custom attendance range and only keeps placeholder data for the same access scope", async () => {
  const march = {
    period: "custom",
    from: "2026-03-01",
    to: "2026-03-31",
  } as const;
  const april = { ...march, from: "2026-04-01", to: "2026-04-30" };
  http.get
    .mockResolvedValueOnce({ data: { event_id: "e1", candidates: ["march"] } })
    .mockImplementation(() => new Promise(() => {}));
  const { result, rerender } = renderHook(
    ({
      period,
      access,
    }: {
      period: AllocationAttendanceWindow;
      access: string;
    }) => useTourAllocation("melbourne", "e1", access, period),
    {
      wrapper: provider(),
      initialProps: {
        period: march as AllocationAttendanceWindow,
        access: "admin",
      },
    },
  );
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  rerender({ period: april, access: "admin" });
  expect(http.get).toHaveBeenLastCalledWith(
    "/api/v1/tour-eoi/allocation/melbourne",
    expect.objectContaining({
      params: {
        event_id: "e1",
        attendance_period: "custom",
        attendance_from: april.from,
        attendance_to: april.to,
      },
    }),
  );
  expect(result.current.isPlaceholderData).toBe(true);
  rerender({ period: april, access: "coordinator" });
  expect(result.current.data).toBeUndefined();
});

it("refreshes both the demand totals and the filtered report for every placement operation", async () => {
  let allocated = 0;
  http.get.mockImplementation(async () => ({
    data: { rows: [], summary: { allocated } },
  }));
  const { result } = renderHook(
    () => ({
      demand: useAllocationReport({ centreId: "mel" }),
      report: useAllocationReport({
        centreId: null,
        allCentres: true,
        eventId: "ev",
      }),
      change: useChangeTourAllocation("melbourne", "ev"),
    }),
    { wrapper: provider() },
  );
  function expectBoth(count: number) {
    expect(result.current.demand.data?.summary.allocated).toBe(count);
    expect(result.current.report.data?.summary.allocated).toBe(count);
  }
  await waitFor(() => expectBoth(0));
  const operations = [
    {
      action: "create",
      body: {
        target_id: "a",
        submission_id: "first",
        notes: "",
        role: "SEVADAR",
      },
    },
    {
      action: "bulk",
      body: {
        target_id: "a",
        submission_ids: ["second", "third"],
        notes: "",
        role: "SEVADAR",
      },
    },
    {
      action: "update",
      id: "first-draft",
      body: { target_id: "b", version: 1, notes: "" },
    },
    { action: "delete", id: "first-draft", version: 2 },
  ] satisfies Parameters<typeof result.current.change.mutateAsync>[0][];
  for (const [index, op] of operations.entries()) {
    allocated = [1, 3, 3, 2][index];
    await result.current.change.mutateAsync(op);
    await waitFor(() => expectBoth(allocated));
    expect(http.get).toHaveBeenCalledTimes((index + 2) * 2);
  }
});
it("does not keep cached tour figures on screen when the reader loses the tour grant", async () => {
  http.get
    .mockResolvedValueOnce({ data: { rows: [], summary: { allocated: 7 } } })
    .mockReturnValueOnce(new Promise(() => {}));
  const { result, rerender } = renderHook(
    () => useAllocationReport({ centreId: "mel" }),
    { wrapper: provider() },
  );
  await waitFor(() => expect(result.current.data?.summary.allocated).toBe(7));
  reader.national_permissions = ["reports.allocation.read"];
  rerender();
  expect(result.current.data).toBeUndefined();
  await waitFor(() => expect(http.get).toHaveBeenCalledTimes(2));
});
it("sends all placement operations to the selected host/event and preserves revisions", async () => {
  const base = "/api/v1/tour-eoi/allocation/sydney/ev/assignments";
  const { result } = renderHook(() => useChangeTourAllocation("sydney", "ev"), {
    wrapper: provider(),
  });
  const fields = { target_id: "t", notes: "", role: "HEAD_SEVADAR" } as const;
  await result.current.mutateAsync({
    action: "create",
    body: { ...fields, submission_id: "sa" },
  });
  expect(http.post).toHaveBeenLastCalledWith(base, {
    ...fields,
    submission_id: "sa",
  });
  await result.current.mutateAsync({
    action: "bulk",
    body: { ...fields, submission_ids: ["sb", "sc"] },
  });
  expect(http.post).toHaveBeenLastCalledWith(base + "/bulk", {
    ...fields,
    submission_ids: ["sb", "sc"],
  });
  await result.current.mutateAsync({
    action: "update",
    id: "id",
    body: { ...fields, version: 2 },
  });
  expect(http.put).toHaveBeenLastCalledWith(base + "/id", {
    ...fields,
    version: 2,
  });
  await result.current.mutateAsync({ action: "delete", id: "id", version: 2 });
  expect(http.delete).toHaveBeenLastCalledWith(base + "/id", {
    params: { version: 2 },
  });
});
it("loads only the opened guest's current review revision without writing a match", async () => {
  http.get.mockResolvedValueOnce({
    data: { id: "guest/a", revision: "current" },
  });
  const { result } = renderHook(
    () => useAllocationGuest("melbourne", "guest/a"),
    {
      wrapper: provider(),
    },
  );
  await waitFor(() => expect(result.current.data?.revision).toBe("current"));
  expect(http.get).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/tour-eoi/allocation/melbourne/guests/guest%2Fa",
    expect.objectContaining({ signal: expect.anything() }),
  );
  expect(http.put).not.toHaveBeenCalled();
});
it("queries a centre-scoped guest queue, requires a search term and sends a revision on unlink", async () => {
  const base = "/api/v1/tour-eoi/allocation/sydney/guests";
  http.get.mockResolvedValue({ data: [] });
  renderHook(() => useAllocationGuests("sydney", "matched", 2), {
    wrapper: provider(),
  });
  expect(http.get).toHaveBeenCalledWith(
    base,
    expect.objectContaining({
      params: { status: "matched", offset: 40, limit: 20 },
    }),
  );
  const { rerender } = renderHook(
    ({ term }) => useGuestMatchOptions("sydney", "guest", term),
    { initialProps: { term: "" }, wrapper: provider() },
  );
  expect(http.get).toHaveBeenCalledTimes(1);
  rerender({ term: "123" });
  expect(http.get).toHaveBeenLastCalledWith(
    base + "/guest/people",
    expect.objectContaining({ params: { search: "123" } }),
  );
  const { result } = renderHook(() => useMatchAllocationGuest("sydney"), {
    wrapper: provider(),
  });
  await result.current.mutateAsync({
    guest: {
      id: "guest",
      guest_name: "A Guest",
      source_location: "canberra",
      source_centre_name: "Canberra",
      display_name: "Person",
      sevadar_id: "a",
      is_linked: true,
      revision: "rev",
    },
    sevadarId: null,
  });
  expect(http.put).toHaveBeenCalledWith(base + "/guest/match", {
    sevadar_id: null,
    revision: "rev",
  });
});
