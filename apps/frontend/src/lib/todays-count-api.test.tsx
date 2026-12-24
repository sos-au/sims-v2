import * as React from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import {
  TODAYS_COUNT_REFRESH_MS,
  useTodaysCount,
  useTodaysCountBreakdown,
} from "./todays-count-api";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn() },
}));

function wrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  };
}

const COUNTS = {
  on_site_now: 42,
  checked_in_today: 118,
  as_of: "2026-12-24T10:30:00+11:00",
};

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("today's count", () => {
  it("reads the open address and refreshes every 60 seconds", async () => {
    expect(TODAYS_COUNT_REFRESH_MS).toBe(60_000);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.get).mockResolvedValue({ data: COUNTS });
    const { result } = renderHook(() => useTodaysCount(), {
      wrapper: wrapper(new QueryClient()),
    });
    await waitFor(() => expect(result.current.data).toEqual(COUNTS));
    expect(api.get).toHaveBeenCalledWith("/api/v1/todays-count");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(api.get).toHaveBeenCalledTimes(2);
  });

  it("asks for the breakdown with the chosen slot size", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { ...COUNTS, slot_minutes: 60, slots: [] },
    });
    const { result } = renderHook(() => useTodaysCountBreakdown(60, true), {
      wrapper: wrapper(new QueryClient()),
    });
    await waitFor(() => expect(result.current.data?.slot_minutes).toBe(60));
    expect(api.get).toHaveBeenCalledWith("/api/v1/todays-count/breakdown", {
      params: { slot_minutes: 60 },
    });
  });

  it("does not ask for the breakdown when disabled", () => {
    renderHook(() => useTodaysCountBreakdown(30, false), {
      wrapper: wrapper(new QueryClient()),
    });
    expect(api.get).not.toHaveBeenCalled();
  });
});
