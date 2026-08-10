import { describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { fetchSangatEvents } from "@/lib/sangat-attendance-api";
import type { SangatEvent } from "@/lib/api-types";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn() },
}));

const get = vi.mocked(api.get);

describe("fetchSangatEvents", () => {
  it("requests every active event for the centre, with no event-type filter", async () => {
    const events = [{ id: "event-1", name: "Sunday satsang" }] as SangatEvent[];
    get.mockResolvedValueOnce({ data: events });

    await expect(fetchSangatEvents("centre-1")).resolves.toEqual(events);

    const [, config] = get.mock.calls[0];
    expect(config?.params).not.toHaveProperty("event_type");
    expect(config?.params).toMatchObject({ centre_id: "centre-1" });
  });
});
