import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { feedback } from "@/lib/feedback";
import type { TourHost } from "@/lib/tour-allocation";
import {
  SYNC_REQUEST_TIMEOUT_MS,
  useRefreshTourEoi,
  useTourEoiCoverage,
  useTourEoiSevadars,
} from "@/lib/tour-eoi-api";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn(), post: vi.fn() },
  fileUrl: vi.fn(),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
    errorFrom: vi.fn(),
  },
}));

const get = vi.mocked(api.get);
const post = vi.mocked(api.post);

afterEach(() => {
  vi.clearAllMocks();
});

function wrapperFor(client: QueryClient) {
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  };
}

function newClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

const run = {
  id: "run-1",
  trigger: "MANUAL",
  status: "SUCCEEDED",
  started_at: "2026-10-18T03:00:00Z",
  finished_at: "2026-10-18T03:00:04Z",
  fetched: 1,
  created: 0,
  updated: 1,
  removed: 0,
  warning: null,
  error: null,
};

describe("useTourEoiSevadars", () => {
  it("requests the selected host and never uses another host's rows as a loading placeholder", async () => {
    get
      .mockResolvedValueOnce({ data: { items: [{ key: "sydney-only" }] } })
      .mockReturnValueOnce(new Promise(() => {}));
    const { result, rerender } = renderHook(
      ({ host }: { host: TourHost }) => useTourEoiSevadars({ host }),
      {
        wrapper: wrapperFor(newClient()),
        initialProps: { host: "sydney" } as { host: TourHost },
      },
    );
    await waitFor(() =>
      expect(result.current.data?.items[0]?.key).toBe("sydney-only"),
    );
    rerender({ host: "perth" });
    expect(result.current.data).toBeUndefined();
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/tour-eoi/sevadars",
      expect.objectContaining({
        params: expect.objectContaining({ host: "perth" }),
      }),
    );
  });
  it("sends every filter, repeating answer= without brackets", async () => {
    get.mockResolvedValue({ data: { items: [] } });
    const { result } = renderHook(
      () =>
        useTourEoiSevadars({
          search: "asha",
          eoi: "submitted",
          matchStatus: "MATCHED",
          availability: "partial",
          sevaCategory: "Satsang",
          sevaArea: "Hall",
          attendanceDay: "sunday",
          attendancePeriod: "custom",
          attendanceFrom: "2026-01-01",
          attendanceTo: "2026-03-31",
          attendanceMin: 2,
          attendanceMax: 9,
          lastTour: "any",
          ageBand: "custom",
          ageMin: 30,
          ageMax: 45,
          gender: "F",
          answers: ["q1:yes", "q2:option:Kitchen"],
          sort: "attendance",
          offset: 50,
          limit: 50,
        }),
      { wrapper: wrapperFor(newClient()) },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(get).toHaveBeenCalledWith("/api/v1/tour-eoi/sevadars", {
      params: {
        search: "asha",
        eoi: "submitted",
        match_status: "MATCHED",
        availability: "partial",
        seva_category: "Satsang",
        seva_area: "Hall",
        attendance_day: "sunday",
        attendance_period: "custom",
        attendance_from: "2026-01-01",
        attendance_to: "2026-03-31",
        attendance_min: 2,
        attendance_max: 9,
        last_tour: "any",
        age_band: "custom",
        age_min: 30,
        age_max: 45,
        gender: "F",
        answer: ["q1:yes", "q2:option:Kitchen"],
        sort: "attendance",
        offset: 50,
        limit: 50,
      },
      paramsSerializer: { indexes: null },
    });
  });

  it("omits unset filters and waits while disabled", async () => {
    get.mockResolvedValue({ data: { items: [] } });
    const client = newClient();
    const disabled = renderHook(() => useTourEoiSevadars({ enabled: false }), {
      wrapper: wrapperFor(client),
    });
    expect(disabled.result.current.fetchStatus).toBe("idle");
    expect(get).not.toHaveBeenCalled();

    const { result } = renderHook(() => useTourEoiSevadars({}), {
      wrapper: wrapperFor(client),
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const [, config] = get.mock.calls[0];
    expect(config?.params).toMatchObject({
      eoi: "all",
      attendance_day: "all",
      attendance_period: "12m",
      attendance_from: undefined,
      attendance_to: undefined,
      age_band: undefined,
      age_min: undefined,
      age_max: undefined,
      sort: "name",
      offset: 0,
      limit: 100,
      search: undefined,
      answer: undefined,
      gender: undefined,
    });
  });
});

describe("useTourEoiCoverage", () => {
  it("reads coverage for the same explicit host as the applicant list", async () => {
    get.mockResolvedValueOnce({ data: { satsang_areas: [] } });
    const { result } = renderHook(() => useTourEoiCoverage({ host: "perth" }), {
      wrapper: wrapperFor(newClient()),
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(get).toHaveBeenCalledWith("/api/v1/tour-eoi/coverage", {
      params: { host: "perth" },
    });
  });
  it("reads the coverage report", async () => {
    get.mockResolvedValue({ data: { satsang_areas: [] } });
    const { result } = renderHook(() => useTourEoiCoverage(), {
      wrapper: wrapperFor(newClient()),
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(get).toHaveBeenCalledWith("/api/v1/tour-eoi/coverage", {
      params: undefined,
    });
  });
});

describe("useRefreshTourEoi", () => {
  function renderRefresh() {
    const client = newClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const utils = renderHook(() => useRefreshTourEoi(), {
      wrapper: wrapperFor(client),
    });
    return { ...utils, invalidate };
  }

  it("posts with a long timeout and reports a successful run", async () => {
    post.mockResolvedValue({ data: { ...run, warning: "2 removed" } });
    const { result, invalidate } = renderRefresh();

    await result.current.mutateAsync();

    expect(post).toHaveBeenCalledWith("/api/v1/tour-eoi/sync", undefined, {
      timeout: SYNC_REQUEST_TIMEOUT_MS,
    });
    expect(feedback.success).toHaveBeenCalledWith({
      title: "Synced 1 submission — 0 new, 1 updated, 0 removed",
      description: "2 removed",
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["tour-eoi"] });
  });

  it("reports a failed run, which is still a 200", async () => {
    post.mockResolvedValue({
      data: { ...run, status: "FAILED", error: "Tour EOI service timed out" },
    });
    const { result } = renderRefresh();

    await result.current.mutateAsync();

    expect(feedback.error).toHaveBeenCalledWith(
      "Refresh failed: Tour EOI service timed out",
    );
  });

  it.each([
    [409, "info", "A sync is already running"],
    [429, "warning", "Please wait a minute before refreshing again"],
  ] as const)("reports HTTP %s", async (status, kind, message) => {
    post.mockRejectedValue({ response: { status } });
    const { result, invalidate } = renderRefresh();

    await expect(result.current.mutateAsync()).rejects.toBeTruthy();

    expect(feedback[kind]).toHaveBeenCalledWith(message);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["tour-eoi"] });
  });

  it("explains other errors through the shared error policy", async () => {
    const error = {
      response: {
        status: 503,
        data: { detail: "Tour EOI integration is not configured" },
      },
    };
    post.mockRejectedValue(error);
    const { result } = renderRefresh();

    await expect(result.current.mutateAsync()).rejects.toBeTruthy();

    expect(feedback.errorFrom).toHaveBeenCalledWith(error, {
      title: "Could not refresh tour EOIs",
      description: "Try again shortly.",
    });
  });

  it("re-reads the status when the outcome is unknown", async () => {
    post.mockRejectedValue({ code: "ECONNABORTED" });
    const { result, invalidate } = renderRefresh();

    await expect(result.current.mutateAsync()).rejects.toBeTruthy();

    await waitFor(() =>
      expect(feedback.info).toHaveBeenCalledWith(
        "Refresh may still be running — status updated",
      ),
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["tour-eoi"] });
    expect(feedback.errorFrom).not.toHaveBeenCalled();
    expect(feedback.error).not.toHaveBeenCalled();
  });
});
