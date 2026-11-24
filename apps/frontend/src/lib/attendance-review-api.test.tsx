import * as React from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import {
  REVIEW_COUNT_REFETCH_MS,
  useDecideReviewEntry,
  useReviewCount,
  useReviewEntries,
} from "./attendance-review-api";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}));

function wrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  };
}

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("review count", () => {
  it("refetches every 60 seconds", async () => {
    expect(REVIEW_COUNT_REFETCH_MS).toBe(60_000);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.get).mockResolvedValue({ data: { waiting: 2 } });
    const client = new QueryClient();
    const { result } = renderHook(() => useReviewCount(), {
      wrapper: wrapper(client),
    });
    await waitFor(() => expect(result.current.data).toBe(2));
    expect(api.get).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(api.get).toHaveBeenCalledTimes(2);
  });

  it("does not ask when disabled", () => {
    const client = new QueryClient();
    renderHook(() => useReviewCount(false), { wrapper: wrapper(client) });
    expect(api.get).not.toHaveBeenCalled();
  });
});

describe("decisions", () => {
  it("refreshes list and count after an approve", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { items: [], total: 0 } });
    vi.mocked(api.post).mockResolvedValue({ data: {} });
    const client = new QueryClient();
    const spy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useDecideReviewEntry("approve"), {
      wrapper: wrapper(client),
    });
    await act(async () => {
      await result.current.mutateAsync({ id: "e1", row_version: 2 });
    });
    expect(api.post).toHaveBeenCalledWith(
      "/api/v1/attendance/review-entries/e1/approve",
      { row_version: 2 },
    );
    expect(spy).toHaveBeenCalledWith({ queryKey: ["attendance-review"] });
  });

  it("refreshes after a 409 too", async () => {
    vi.mocked(api.post).mockRejectedValue({ response: { status: 409 } });
    const client = new QueryClient();
    const spy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useDecideReviewEntry("reject"), {
      wrapper: wrapper(client),
    });
    await act(async () => {
      await result.current
        .mutateAsync({ id: "e1", row_version: 2, note: "no good" })
        .catch(() => undefined);
    });
    expect(api.post).toHaveBeenCalledWith(
      "/api/v1/attendance/review-entries/e1/reject",
      { row_version: 2, note: "no good" },
    );
    expect(spy).toHaveBeenCalledWith({ queryKey: ["attendance-review"] });
  });

  it("lists with view, centre, limit and offset", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: { items: [], total: 0 } });
    const client = new QueryClient();
    renderHook(() => useReviewEntries("mine", "c1", 50), {
      wrapper: wrapper(client),
    });
    await waitFor(() => expect(api.get).toHaveBeenCalled());
    expect(api.get).toHaveBeenCalledWith("/api/v1/attendance/review-entries", {
      params: { view: "mine", centre_id: "c1", limit: 50, offset: 50 },
    });
  });
});
