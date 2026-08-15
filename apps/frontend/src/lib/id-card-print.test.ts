import { describe, expect, it } from "vitest";
import { retainSelectableSelection } from "@/lib/id-card-print";

describe("retainSelectableSelection", () => {
  it("removes selected cards that become ineligible", () => {
    const selected = new Set(["draft-1", "draft-2"]);

    expect(retainSelectableSelection(selected, new Set(["draft-2"]))).toEqual(
      new Set(["draft-2"]),
    );
  });

  it("preserves selected set when every card remains eligible", () => {
    const selected = new Set(["draft-1"]);

    expect(retainSelectableSelection(selected, new Set(["draft-1"]))).toBe(
      selected,
    );
  });
});
