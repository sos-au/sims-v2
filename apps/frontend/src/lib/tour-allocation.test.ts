import { describe, expect, it } from "vitest";
import { isNationalTourPlanner, mayAllocateTour } from "@/lib/tour-allocation";

const planner = {
  roles: ["CUSTOM_TOUR_COMMITTEE"],
  is_national: true,
  national_permissions: ["tour_eoi.read", "tour_eoi.allocate", "tour.manage"],
};

describe("isNationalTourPlanner", () => {
  it("accepts any national role holding the planning permissions", () => {
    expect(isNationalTourPlanner(planner)).toBe(true);
    expect(mayAllocateTour(planner)).toBe(true);
  });
  it.each([
    { ...planner, is_national: false },
    { ...planner, national_permissions: ["tour_eoi.read", "tour.manage"] },
    {
      ...planner,
      national_permissions: ["tour_eoi.read", "tour_eoi.allocate"],
    },
    { ...planner, national_permissions: ["tour_eoi.allocate", "tour.manage"] },
  ])("refuses a user without every national planning permission", (user) => {
    expect(isNationalTourPlanner(user)).toBe(false);
  });
});
