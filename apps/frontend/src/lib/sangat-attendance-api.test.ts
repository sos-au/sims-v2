import { describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { fetchSangatEvents } from "@/lib/sangat-attendance-api";
import type { SangatEvent } from "@/lib/api-types";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn() },
}));

const get = vi.mocked(api.get);

describe("fetchSangatEvents", () => {
  it("pages active events without an event-type filter", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => ({
      id: `event-${index}`,
      name: `Satsang ${index}`,
    })) as SangatEvent[];
    const finalPage = [
      { id: "event-500", name: "Sunday satsang" },
    ] as SangatEvent[];
    get
      .mockResolvedValueOnce({ data: firstPage })
      .mockResolvedValueOnce({ data: finalPage });

    await expect(fetchSangatEvents("centre-1")).resolves.toEqual([
      ...firstPage,
      ...finalPage,
    ]);

    expect(get).toHaveBeenNthCalledWith(1, "/api/v1/events", {
      params: { centre_id: "centre-1", limit: 500, offset: 0 },
    });
    expect(get).toHaveBeenNthCalledWith(2, "/api/v1/events", {
      params: { centre_id: "centre-1", limit: 500, offset: 500 },
    });
  });
});
