import { describe, expect, it } from "vitest";
import { displayReference } from "@/lib/id-display";

describe("displayReference", () => {
  it("prefers canonical human references", () => {
    expect(displayReference("SVD-MEL-000123", 42)).toBe("SVD-MEL-000123");
  });

  it("uses legacy IDs when canonical reference is unavailable", () => {
    expect(displayReference(null, 42)).toBe("#42");
  });

  it("uses the explicit fallback when no reference exists", () => {
    expect(displayReference()).toBe("Unavailable");
  });
});
