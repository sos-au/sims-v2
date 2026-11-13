import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const root = join(__dirname, "../app/(app)");
const retired = ["attendance", "write"].join(".");
const read = (p: string) => readFileSync(join(root, p), "utf8");

describe("attendance permission gates", () => {
  it("gates manual attendance on attendance.manual", () => {
    const src = read("attendance/page.tsx");
    expect(src).not.toContain(retired);
    expect(src).toContain('<Can permission="attendance.manual"');
  });

  it("gates intake actions on attendance.import", () => {
    const src = read("attendance-intake/page.tsx");
    expect(src).not.toContain(retired);
    expect(src).toContain('canInCentre("attendance.import"');
    expect(src).toContain('<Can permission="attendance.import"');
  });

  it("gates profile check-in on manual and correction on edit", () => {
    const src = read("sevadars/[sevadarId]/page.tsx");
    expect(src).toContain('<Can permission="attendance.manual"');
    expect(src).toContain('canInCentre("attendance.edit"');
    expect(src).not.toContain(retired);
  });
});
