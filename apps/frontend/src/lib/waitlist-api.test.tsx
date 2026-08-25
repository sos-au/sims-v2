import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { useBulkUpdateContactPreference } from "@/lib/waitlist-api";

vi.mock("@/lib/api", () => ({
  default: { patch: vi.fn() },
  fileUrl: vi.fn(),
}));

const patch = vi.mocked(api.patch);

afterEach(() => {
  vi.clearAllMocks();
});

function renderBulkHook() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const utils = renderHook(() => useBulkUpdateContactPreference(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  return { ...utils, invalidate };
}

describe("useBulkUpdateContactPreference", () => {
  it("PATCHes every selected entry with the chosen preference", async () => {
    patch.mockResolvedValue({ data: {} });
    const { result } = renderBulkHook();

    await result.current.mutateAsync({
      ids: ["entry-1", "entry-2"],
      preference: "NO",
    });

    expect(patch).toHaveBeenCalledTimes(2);
    expect(patch).toHaveBeenCalledWith(
      "/api/v1/waitlist/entry-1",
      {
        contact_preference: "NO",
      },
      { timeout: 20_000 },
    );
    expect(patch).toHaveBeenCalledWith(
      "/api/v1/waitlist/entry-2",
      {
        contact_preference: "NO",
      },
      { timeout: 20_000 },
    );
  });

  it("invalidates the list and cached entry details on success", async () => {
    patch.mockResolvedValue({ data: {} });
    const { result, invalidate } = renderBulkHook();

    await result.current.mutateAsync({ ids: ["entry-1"], preference: "YES" });

    await waitFor(() => {
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["waitlist"] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["waitlist-entry"] });
    });
  });

  it("returns per-entry results when one PATCH fails", async () => {
    patch
      .mockResolvedValueOnce({ data: {} })
      .mockRejectedValueOnce(new Error("boom"));
    const { result } = renderBulkHook();

    await expect(
      result.current.mutateAsync({
        ids: ["entry-1", "entry-2"],
        preference: "YES",
      }),
    ).resolves.toEqual({
      updatedIds: ["entry-1"],
      failedIds: ["entry-2"],
    });
  });
});
