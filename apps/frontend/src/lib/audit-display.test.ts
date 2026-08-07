import { describe, expect, it } from "vitest";
import { displayCorrelation, redactInternalUuid } from "@/lib/audit-display";

describe("audit display values", () => {
  it("redacts internal UUID values", () => {
    expect(redactInternalUuid("0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21")).toBe(
      "Internal reference",
    );
  });

  it("redacts UUIDs nested inside audit values", () => {
    expect(
      redactInternalUuid(
        '{"family_id":"0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21"}',
      ),
    ).toBe('{"family_id":"Internal reference"}');
  });

  it("keeps safe values visible", () => {
    expect(redactInternalUuid("SGT-MEL-000001")).toBe("SGT-MEL-000001");
  });

  it("does not expose UUID correlation values", () => {
    expect(displayCorrelation("0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21")).toBe(
      "Internal trace",
    );
    expect(
      displayCorrelation("trace-0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21-suffix"),
    ).toBe("Internal trace");
    expect(displayCorrelation("corr-1")).toBe("corr-1");
  });
});
