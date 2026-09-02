import { beforeEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import {
  findDuplicateCandidates,
  recordDuplicateReview,
} from "./duplicate-matching-api";

vi.mock("@/lib/api", () => ({
  default: { post: vi.fn() },
}));

const post = vi.mocked(api.post);

describe("duplicate matching API", () => {
  beforeEach(() => vi.resetAllMocks());

  it("posts the complete comparison request", async () => {
    const candidates = [
      {
        candidate_id: "person-1",
        score: 90,
        reasons: [],
        emergency_contacts: [],
      },
    ];
    post.mockResolvedValueOnce({ data: candidates } as never);

    await expect(
      findDuplicateCandidates({
        centre_id: "centre-1",
        name: "Synthetic Person",
      }),
    ).resolves.toEqual(candidates);
    expect(post).toHaveBeenCalledWith("/api/v1/duplicate-matching/candidates", {
      centre_id: "centre-1",
      name: "Synthetic Person",
    });
  });

  it("posts field decisions and selected result", async () => {
    const review = {
      id: "review-1",
      centre_id: "centre-1",
      candidate_ids: ["person-1"],
      score: 90,
      action: "USE_EXISTING" as const,
      field_decisions: { mobile: "USE_SUBMITTED" },
      result_sangat_id: "person-1",
    };
    post.mockResolvedValueOnce({ data: review } as never);

    await expect(recordDuplicateReview(review)).resolves.toEqual(review);
    expect(post).toHaveBeenCalledWith(
      "/api/v1/duplicate-matching/reviews",
      review,
    );
  });
});
