import { describe, expect, it } from "vitest";
import { landingPath } from "@/lib/landing-path";

function permissions(values: string[]) {
  const available = new Set(values);
  return (permission: string | string[]) =>
    (Array.isArray(permission) ? permission : [permission]).some((item) =>
      available.has(item),
    );
}

describe("landingPath", () => {
  it("prefers Sangat when available", () => {
    expect(landingPath(permissions(["sangat.read", "waitlist.read"]))).toBe(
      "/sangat",
    );
  });

  it("chooses first permitted workspace when Sangat is unavailable", () => {
    expect(landingPath(permissions(["id_cards.read"]))).toBe("/id-cards");
    expect(landingPath(permissions(["sangat_attendance.read"]))).toBe(
      "/sangat-attendance",
    );
  });

  it("falls back to settings when no workspace permission exists", () => {
    expect(landingPath(permissions([]))).toBe("/settings");
  });
});

describe("landingPath for QR-only users", () => {
  it("returns the check-in screen when the user is QR-only", () => {
    expect(landingPath(permissions(["attendance.qr"]), true)).toBe("/check-in");
  });
});
