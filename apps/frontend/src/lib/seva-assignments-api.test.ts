import { beforeEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { bulkAssignSeva, bulkFinishSeva } from "./seva-assignments-api";

vi.mock("@/lib/api", () => ({
  default: { post: vi.fn(), patch: vi.fn(), get: vi.fn() },
}));

const post = vi.mocked(api.post);

beforeEach(() => {
  post.mockReset();
});

describe("bulkAssignSeva", () => {
  it("assigns all sevadars in one atomic request", async () => {
    post.mockResolvedValue({ data: [{ id: "seva-1" }, { id: "seva-2" }] });

    const records = await bulkAssignSeva(["s1", "s2"], {
      event_id: "event-1",
      seva_area_id: "leaf-1",
      role: "SEVADAR",
      start_date: "2026-10-21",
      comments: null,
    });

    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/api/v1/seva/bulk-assign", {
      sevadar_ids: ["s1", "s2"],
      event_id: "event-1",
      seva_area_id: "leaf-1",
      role: "SEVADAR",
      start_date: "2026-10-21",
      comments: null,
    });
    expect(records).toEqual([{ id: "seva-1" }, { id: "seva-2" }]);
  });

  it("propagates failure so the caller knows nothing was assigned", async () => {
    post.mockRejectedValue({
      response: { data: { detail: "Sevadar s2: Only Active Sevadars…" } },
    });

    await expect(
      bulkAssignSeva(["s1", "s2"], {
        event_id: "event-1",
        seva_area_id: "leaf-1",
        role: "SEVADAR",
        start_date: null,
        comments: null,
      }),
    ).rejects.toBeTruthy();
    expect(post).toHaveBeenCalledTimes(1);
  });
});

describe("bulkFinishSeva", () => {
  it("closes all assignments in one atomic request", async () => {
    post.mockResolvedValue({ data: [{ id: "seva-1" }, { id: "seva-2" }] });

    const records = await bulkFinishSeva(["seva-1", "seva-2"], "2026-10-21");

    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/api/v1/seva/bulk-finish", {
      seva_ids: ["seva-1", "seva-2"],
      end_date: "2026-10-21",
    });
    expect(records).toHaveLength(2);
  });
});
