import { describe, expect, it } from "vitest";
import { isTourWorkspacePath, landingPath } from "@/lib/landing-path";
import {
  hasCoordinatorTourAccess,
  isTourCoordinatorOnly,
} from "@/lib/tour-allocation";

function permissions(values: string[]) {
  const available = new Set(values);
  return (permission: string | string[]) =>
    (Array.isArray(permission) ? permission : [permission]).some((item) =>
      available.has(item),
    );
}

describe("landingPath", () => {
  it("lands tour-only accounts on EOIs and admits only report, setup and event routes", () => {
    const pure = {
      roles: ["TOUR_COORDINATOR"],
      permissions: ["tour_eoi.read", "tour_eoi.allocate"],
    };
    expect(isTourCoordinatorOnly(pure)).toBe(true);
    expect(
      isTourCoordinatorOnly({
        ...pure,
        permissions: [...pure.permissions, "sangat.read"],
      }),
    ).toBe(false);
    expect(landingPath(permissions(pure.permissions))).toBe("/tour-eoi");
    for (const path of [
      "/tour-eoi",
      "/tour-eoi/allocation",
      "/tour-prashad",
      "/tour-eoi/allocation/sydney/event-123",
    ])
      expect(isTourWorkspacePath(path)).toBe(true);
    for (const path of [
      "/",
      "/settings",
      "/settings/tour-eoi",
      "/allocation",
      "/tour-eoi/settings",
      "/sangat/123",
    ])
      expect(isTourWorkspacePath(path)).toBe(false);
  });
  it("does not combine read and allocate across two hosts", () => {
    const user = {
      roles: ["TOUR_COORDINATOR"],
      is_national: false,
      national_permissions: [],
      permissions_by_centre: {
        mel: ["tour_eoi.read"],
        syd: ["tour_eoi.allocate"],
      },
    };
    expect(hasCoordinatorTourAccess(user)).toBe(false);
  });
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

describe("landingPath for the attendance import", () => {
  it("lands on the import only with its permission on the database centre", () => {
    const anywhere = permissions(["attendance_import.read"]);
    expect(landingPath(anywhere, false, permissions([]))).toBe("/settings");
    expect(landingPath(permissions([]), false, anywhere)).toBe(
      "/attendance-intake",
    );
  });
});

describe("landingPath for today's count", () => {
  const breakdown = permissions(["todays_count.breakdown"]);

  it("lands on the page only with the breakdown on the database centre", () => {
    expect(landingPath(breakdown, false, permissions([]))).toBe("/settings");
    expect(landingPath(permissions([]), false, breakdown)).toBe(
      "/todays_count",
    );
  });

  it("prefers any other workspace", () => {
    const both = permissions(["todays_count.breakdown", "sevadar.read"]);
    expect(landingPath(both, false, both)).toBe("/sevadars");
  });
});

describe("landingPath for QR-only users", () => {
  it("returns the check-in screen when the user is QR-only", () => {
    expect(landingPath(permissions(["attendance.qr"]), true)).toBe("/check-in");
  });
});
