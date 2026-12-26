import { describe, expect, it } from "vitest";
import { labelEvery, niceScale } from "./chart-scale";

describe("niceScale", () => {
  it("rounds the top up to a readable step", () => {
    expect(niceScale(47)).toEqual({ max: 50, ticks: [0, 10, 20, 30, 40, 50] });
    expect(niceScale(118)).toEqual({ max: 150, ticks: [0, 50, 100, 150] });
    expect(niceScale(3)).toEqual({ max: 3, ticks: [0, 1, 2, 3] });
  });

  it("keeps a scale for an all-zero day", () => {
    expect(niceScale(0)).toEqual({ max: 1, ticks: [0, 1] });
  });

  it("never gives more than six ticks", () => {
    for (const value of [1, 7, 9, 11, 19, 23, 99, 101, 999, 2400]) {
      const { max, ticks } = niceScale(value);
      expect(max).toBeGreaterThanOrEqual(value);
      expect(ticks.length).toBeLessThanOrEqual(6);
      expect(ticks.at(-1)).toBe(max);
    }
  });
});

describe("labelEvery", () => {
  it("labels every slot when there is room", () => {
    expect(labelEvery(6, 600, 72)).toBe(1);
  });

  it("skips slots so labels do not touch", () => {
    expect(labelEvery(32, 900, 72)).toBe(3);
    expect(labelEvery(32, 320, 72)).toBe(8);
  });

  it("copes with no slots", () => {
    expect(labelEvery(0, 600, 72)).toBe(1);
  });
});
