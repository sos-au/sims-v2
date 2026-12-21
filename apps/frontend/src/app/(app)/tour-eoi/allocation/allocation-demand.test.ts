import { describe, expect, it } from "vitest";
import { allocationDemand, demandStatus } from "./allocation-demand";

const area = (required_count: number, assigned_count: number) => ({
  id: "t1",
  label: "Hall",
  required_count,
  assigned_count,
});

describe("allocationDemand", () => {
  it("names the number of people to remove to stay within demand", () => {
    expect(allocationDemand(area(5, 4), 3).warning).toBe(
      "Over demand by 2: 7 allocated after saving, 5 requested. To stay within demand, remove 2 people.",
    );
    expect(allocationDemand(area(5, 5), 1).warning).toBe(
      "Over demand by 1: 6 allocated after saving, 5 requested. To stay within demand, remove 1 person.",
    );
  });

  it("does not warn when nothing is added or the area stays within demand", () => {
    expect(allocationDemand(area(5, 7), 0).warning).toBeNull();
    expect(allocationDemand(area(5, 3), 2)).toEqual({
      remaining: 0,
      warning: null,
    });
  });
});

describe("demandStatus", () => {
  it("uses demand for every state of an area", () => {
    expect(demandStatus(1)).toBe("1 place left");
    expect(demandStatus(3)).toBe("3 places left");
    expect(demandStatus(0)).toBe("Demand met");
    expect(demandStatus(-2)).toBe("2 over demand");
  });
});
