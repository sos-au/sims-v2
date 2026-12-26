import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const root = join(__dirname, "../app/(app)");
const retired = ["attendance", "write"].join(".");
const read = (p: string) => readFileSync(join(root, p), "utf8");
const lib = (p: string) => readFileSync(join(__dirname, p), "utf8");

describe("attendance permission gates", () => {
  it("gates manual attendance on attendance.manual", () => {
    const src = read("attendance/page.tsx");
    expect(src).not.toContain(retired);
    expect(src).toContain('<Can permission="attendance.manual"');
  });

  it("gates the import page and its actions on attendance_import codes", () => {
    const page = read("attendance-intake/page.tsx");
    const parts = [
      "counts-strip.tsx",
      "last-action-bar.tsx",
      "person-card.tsx",
      "person-check-ins.tsx",
      "find-sevadar.tsx",
      "delete-dialog.tsx",
      "upload-dialog.tsx",
    ].map((name) => lib(`../components/attendance-import/${name}`));
    expect(page).toContain('canInCentre("attendance_import.read"');
    expect(page).toContain('"attendance_import.match"');
    expect(parts[2]).toContain('"attendance_import.match"');
    expect(parts[5]).toContain('"attendance_import.delete"');
    expect(parts[6]).toContain('"attendance_import.upload"');
    for (const src of [page, ...parts]) {
      expect(src).not.toContain(retired);
      expect(src).not.toContain('"attendance.import"');
    }
  });

  it("gates the temporary profile screen on the temporary_profile codes", () => {
    const page = read("temporary-cards/page.tsx");
    const row = lib("../components/temporary-cards/temporary-subject-row.tsx");
    expect(row).toContain('<Can permission="temporary_profile.write"');
    expect(page).toContain("TemporarySubjectRow");
    const sidebar = lib("../components/shell/sidebar.tsx");
    expect(sidebar).toMatch(
      /label: "Temporary cards",\s+icon: "id",\s+homeCentrePerm: \["temporary_profile.read", "temporary_profile.write"\]/,
    );
    for (const src of [page, row, sidebar]) {
      expect(src).not.toContain('"attendance.import"');
    }
  });

  it("shows the import menu item and landing only for attendance_import.read", () => {
    const sidebar = lib("../components/shell/sidebar.tsx");
    expect(sidebar).toMatch(
      /label: "Attendance Import",\s+icon: "attendance",\s+homeCentrePerm: "attendance_import.read"/,
    );
    const landing = lib("landing-path.ts");
    expect(landing).toContain(
      'canImport("attendance_import.read")) return "/attendance-intake"',
    );
    expect(landing).not.toContain('can("attendance.read")');
  });

  it("gates profile check-in on manual and correction on edit", () => {
    const src = read("sevadars/[sevadarId]/page.tsx");
    expect(src).toContain('<Can permission="attendance.manual"');
    expect(src).toContain('canInCentre("attendance.edit"');
    expect(src).not.toContain(retired);
  });
});
