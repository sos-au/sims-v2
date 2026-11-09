import { describe, expect, it } from "vitest";
import {
  auditLogHref,
  displayCorrelation,
  displayCell,
  plainRecordName,
} from "@/lib/audit-display";

describe("audit display values", () => {
  it("hides canonical UUID correlation values", () => {
    expect(displayCorrelation("0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21")).toBe(
      "Reference unavailable",
    );
    expect(
      displayCorrelation("trace-0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21-suffix"),
    ).toBe("Reference unavailable");
    expect(displayCorrelation("corr-1")).toBe("corr-1");
  });

  it("builds record history links with optional centre scope", () => {
    expect(auditLogHref("sevadar")).toBe(
      "/settings/activity-log?entity_type=sevadar",
    );
    expect(auditLogHref("sevadar", "SVD-MEL-000001")).toBe(
      "/settings/activity-log?entity_type=sevadar&entity_reference=SVD-MEL-000001",
    );
    expect(auditLogHref("user")).toBe(
      "/settings/activity-log?entity_type=user",
    );
  });
});

describe("audit cell text", () => {
  it("shows server text, or a dash when it is empty", () => {
    expect(displayCell("Not printed")).toBe("Not printed");
    expect(displayCell("")).toBe("—");
    expect(displayCell(null)).toBe("—");
  });

  it("makes a plain name from a record type code", () => {
    expect(plainRecordName("gift_basket")).toBe("Gift basket");
  });
});
