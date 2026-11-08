import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  auditLogHref,
  displayCorrelation,
  formatAuditValue,
} from "@/lib/audit-display";
import { setDisplayTimeZone } from "@/lib/utils";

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

describe("formatAuditValue dates", () => {
  beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));
  afterEach(() => setDisplayTimeZone(null));

  it("shows the database centre date for a timestamp field", () => {
    // 09:00 in Melbourne on 3 Aug is still 2 Aug in UTC.
    expect(formatAuditValue("confirmed_at", "2026-08-02T23:00:00Z")).toBe(
      "03 Aug 2026",
    );
    expect(formatAuditValue("opens_at", "2026-08-02 23:00:00")).toBe(
      "03 Aug 2026",
    );
  });

  it("keeps a date-only value on its calendar date", () => {
    expect(formatAuditValue("start_date", "2026-08-02")).toBe("02 Aug 2026");
  });

  it("shows date-time fields in the database centre zone", () => {
    expect(formatAuditValue("created_at", "2026-08-02T23:00:00Z")).toBe(
      "03 Aug 2026, 09:00 am",
    );
  });
});
