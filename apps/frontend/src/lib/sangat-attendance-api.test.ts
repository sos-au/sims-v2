import { beforeEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { fetchSangatEvents } from "@/lib/sangat-attendance-events-api";
import type { SangatEvent } from "@/lib/api-types";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn() },
}));

const get = vi.mocked(api.get);

describe("fetchSangatEvents", () => {
  beforeEach(() => vi.clearAllMocks());

  it("gets active Satsang events for the centre", async () => {
    const events = [{ id: "event-1", name: "Sunday satsang" }] as SangatEvent[];
    get.mockResolvedValueOnce({ data: events });

    await expect(fetchSangatEvents("centre-1")).resolves.toEqual(events);

    expect(get).toHaveBeenCalledWith("/api/v1/events", {
      params: {
        centre_id: "centre-1",
        attendance_eligible: true,
        limit: 500,
        offset: 0,
      },
    });
  });

  it("fails explicitly when regular event options exceed the selector limit", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => ({
      id: `event-${index}`,
      name: `Satsang ${index}`,
    })) as SangatEvent[];
    const overflow = [
      { id: "event-500", name: "Sunday satsang" },
    ] as SangatEvent[];
    get
      .mockResolvedValueOnce({ data: firstPage })
      .mockResolvedValueOnce({ data: overflow });

    await expect(fetchSangatEvents("centre-1")).rejects.toThrow(
      "Too many active regular events for attendance selection",
    );

    expect(get).toHaveBeenNthCalledWith(1, "/api/v1/events", {
      params: {
        centre_id: "centre-1",
        attendance_eligible: true,
        limit: 500,
        offset: 0,
      },
    });
    expect(get).toHaveBeenNthCalledWith(2, "/api/v1/events", {
      params: {
        centre_id: "centre-1",
        attendance_eligible: true,
        limit: 1,
        offset: 500,
      },
    });
  });

  it("accepts exactly the selector limit when no further events exist", async () => {
    const events = Array.from({ length: 500 }, (_, index) => ({
      id: `event-${index}`,
      name: `Satsang ${index}`,
    })) as SangatEvent[];
    get
      .mockResolvedValueOnce({ data: events })
      .mockResolvedValueOnce({ data: [] });

    await expect(fetchSangatEvents("centre-1")).resolves.toEqual(events);
  });
});
