import { beforeEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { bulkAssignSeva, bulkFinishSeva } from "./seva-assignments-api";

vi.mock("@/lib/api", () => ({
  default: { post: vi.fn(), patch: vi.fn(), get: vi.fn() },
}));

const post = vi.mocked(api.post);
const patch = vi.mocked(api.patch);

beforeEach(() => {
  post.mockReset();
  patch.mockReset();
});

describe("bulkAssignSeva", () => {
  it("creates one assignment per sevadar and reports per-person failures", async () => {
    post
      .mockResolvedValueOnce({ data: {} })
      .mockRejectedValueOnce({
        response: { data: { detail: "Sevadar already has active seva" } },
      })
      .mockResolvedValueOnce({ data: {} });

    const outcomes = await bulkAssignSeva(["s1", "s2", "s3"], {
      event_id: "event-1",
      seva_area_id: "leaf-1",
      role: "SEVADAR",
      start_date: "2026-10-21",
      comments: null,
    });

    expect(post).toHaveBeenCalledTimes(3);
    expect(post).toHaveBeenCalledWith("/api/v1/sevadars/s1/seva", {
      event_id: "event-1",
      seva_area_id: "leaf-1",
      role: "SEVADAR",
      start_date: "2026-10-21",
      comments: null,
    });
    expect(outcomes).toEqual([
      { id: "s1", ok: true },
      { id: "s2", ok: false, error: "Sevadar already has active seva" },
      { id: "s3", ok: true },
    ]);
  });
});

describe("bulkFinishSeva", () => {
  it("closes each assignment with the shared end date", async () => {
    patch.mockResolvedValue({ data: {} });

    const outcomes = await bulkFinishSeva(["seva-1", "seva-2"], "2026-10-21");

    expect(patch).toHaveBeenCalledTimes(2);
    expect(patch).toHaveBeenCalledWith("/api/v1/seva/seva-1", {
      status: "CLOSED",
      end_date: "2026-10-21",
    });
    expect(outcomes).toEqual([
      { id: "seva-1", ok: true },
      { id: "seva-2", ok: true },
    ]);
  });
});
