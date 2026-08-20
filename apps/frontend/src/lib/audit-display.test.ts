import { describe, expect, it } from "vitest";
import { displayCorrelation } from "@/lib/audit-display";

describe("audit display values", () => {
  it("keeps correlation values visible", () => {
    expect(displayCorrelation("0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21")).toBe(
      "0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21",
    );
    expect(
      displayCorrelation("trace-0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21-suffix"),
    ).toBe("trace-0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21-suffix");
    expect(displayCorrelation("corr-1")).toBe("corr-1");
  });
});
