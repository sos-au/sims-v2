import { describe, expect, it } from "vitest";
import { phoneTreeYesNoLabel } from "./phone-tree-values";

describe("phoneTreeYesNoLabel", () => {
  it.each([
    [true, "Yes"],
    [false, "No"],
    [null, "—"],
    [undefined, "—"],
  ] as const)("formats %s as %s", (value, expected) => {
    expect(phoneTreeYesNoLabel(value)).toBe(expected);
  });
});
