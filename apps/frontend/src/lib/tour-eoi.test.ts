import { describe, expect, it } from "vitest";
import type {
  TourEoiQuestion,
  TourEoiRun,
  TourEoiSevadarRow,
  TourEoiStatus,
} from "@/lib/api-types";
import {
  ageGenderLabel,
  answerEntries,
  answerFilterOptions,
  answerParams,
  attendanceApplied,
  attendanceBounds,
  attendanceParams,
  attendanceUnit,
  autoSyncLabel,
  coveragePercent,
  formatAnswerValue,
  formatCentreDate,
  formatCentreDateTime,
  ineligibleNote,
  lastTourSevaView,
  legacyIdLabel,
  matchMeta,
  parseUtc,
  runSummary,
  runTriggerLabel,
  segmentCount,
  sevaLabel,
  sevaPath,
  syncBadge,
  wasEdited,
} from "@/lib/tour-eoi";

function run(overrides: Partial<TourEoiRun> = {}): TourEoiRun {
  return {
    id: "run-1",
    trigger: "SCHEDULED",
    status: "SUCCEEDED",
    started_at: "2026-10-18T03:00:00Z",
    finished_at: "2026-10-18T03:00:05Z",
    fetched: 3,
    created: 1,
    updated: 2,
    removed: 0,
    warning: null,
    error: null,
    ...overrides,
  };
}

function status(overrides: Partial<TourEoiStatus> = {}): TourEoiStatus {
  return {
    configured: true,
    enabled: true,
    interval_minutes: 180,
    running: false,
    last_run: run(),
    last_success_at: "2026-10-18T03:00:00Z",
    consecutive_failures: 0,
    stale: false,
    next_due_at: null,
    ...overrides,
  };
}

function question(overrides: Partial<TourEoiQuestion>): TourEoiQuestion {
  return {
    id: "q1",
    prompt: "Question",
    question_type: "short_text",
    options: [],
    position: 1,
    active: true,
    ...overrides,
  };
}

function row(overrides: Partial<TourEoiSevadarRow> = {}): TourEoiSevadarRow {
  return {
    key: "sev-1",
    sevadar_id: "sev-1",
    legacy_sevadar_id: 1234,
    display_name: "Asha Patel",
    gender: "F",
    age: 34,
    eligible: true,
    sevadar_status: "Active",
    attendance_12m: 4,
    existing_seva: [],
    last_tour_seva: null,
    submission: null,
    ...overrides,
  };
}

describe("attendanceBounds", () => {
  it("filters nothing without an operator or a number", () => {
    expect(attendanceBounds("", "5", "")).toEqual({});
    expect(attendanceBounds("gte", "", "")).toEqual({});
    expect(attendanceBounds("between", "", "")).toEqual({});
  });

  it("turns each comparison into inclusive bounds", () => {
    expect(attendanceBounds("gt", "5", "")).toEqual({ min: 6 });
    expect(attendanceBounds("gte", "5", "")).toEqual({ min: 5 });
    expect(attendanceBounds("lt", "5", "")).toEqual({ max: 4 });
    expect(attendanceBounds("lte", "5", "")).toEqual({ max: 5 });
    expect(attendanceBounds("eq", "5", "")).toEqual({ min: 5, max: 5 });
  });

  it("returns null for comparisons that can match nobody", () => {
    expect(attendanceBounds("lt", "0", "")).toBeNull();
    expect(attendanceBounds("gt", "1000", "")).toBeNull();
  });

  it("filters 'between' on either box alone and orders the bounds", () => {
    expect(attendanceBounds("between", "3", "8")).toEqual({ min: 3, max: 8 });
    expect(attendanceBounds("between", "8", "3")).toEqual({ min: 3, max: 8 });
    expect(attendanceBounds("between", "3", "")).toEqual({ min: 3 });
    expect(attendanceBounds("between", "", "5")).toEqual({ min: 0, max: 5 });
  });

  it("clamps counts to the accepted range and ignores junk", () => {
    expect(attendanceBounds("gte", "5000", "")).toEqual({ min: 1000 });
    expect(attendanceBounds("gte", "abc", "")).toEqual({});
  });
});

describe("attendance params", () => {
  it("sends a nobody-matches comparison as an empty range", () => {
    expect(attendanceParams(null)).toEqual({
      attendanceMin: 1,
      attendanceMax: 0,
    });
    expect(attendanceParams({ min: 2 })).toEqual({
      attendanceMin: 2,
      attendanceMax: undefined,
    });
  });

  it("counts a comparison as applied only once it bounds something", () => {
    expect(attendanceApplied({})).toBe(false);
    expect(attendanceApplied({ max: 3 })).toBe(true);
    expect(attendanceApplied(null)).toBe(true);
  });

  it("names the unit for the attendance day", () => {
    expect(attendanceUnit("")).toBe("days");
    expect(attendanceUnit("all", 1)).toBe("day");
    expect(attendanceUnit("saturday", 2)).toBe("Saturdays");
    expect(attendanceUnit("sunday", 1)).toBe("Sunday");
    expect(attendanceUnit("weird")).toBe("days");
  });
});

describe("datetimes", () => {
  it("reads API datetimes as UTC, with or without a zone suffix", () => {
    expect(parseUtc("2026-10-18T03:00:00Z")?.toISOString()).toBe(
      "2026-10-18T03:00:00.000Z",
    );
    expect(parseUtc("2026-10-18T03:00:00")?.toISOString()).toBe(
      "2026-10-18T03:00:00.000Z",
    );
    expect(parseUtc("2026-10-18T14:00:00+11:00")?.toISOString()).toBe(
      "2026-10-18T03:00:00.000Z",
    );
    expect(parseUtc("not a date")).toBeNull();
    expect(parseUtc(null)).toBeNull();
  });

  it("formats in the EOI centre's zone, defaulting to Melbourne", () => {
    const melbourne = formatCentreDateTime("2026-10-18T03:00:00Z");
    expect(melbourne).toMatch(/^18 Oct 2026, 2:00\s?pm AEDT$/);
    expect(
      formatCentreDateTime("2026-10-18T03:00:00Z", "Australia/Perth"),
    ).toMatch(/^18 Oct 2026, 11:00\s?am AWST$/);
    expect(formatCentreDate("2026-10-17T14:30:00Z")).toBe("18 Oct 2026");
    expect(formatCentreDate("2026-10-17T14:30:00Z", "Australia/Perth")).toBe(
      "17 Oct 2026",
    );
  });

  it("falls back to Melbourne for an unknown zone and dashes empty values", () => {
    expect(formatCentreDateTime("2026-10-18T03:00:00Z", "Not/AZone")).toBe(
      formatCentreDateTime("2026-10-18T03:00:00Z"),
    );
    expect(formatCentreDateTime(null)).toBe("—");
    expect(formatCentreDate(undefined)).toBe("—");
  });

  it("treats an EOI as edited only when updated over a minute later", () => {
    const sub = (updated: string) => ({
      remote_submitted_at: "2026-10-10T01:00:00Z",
      remote_updated_at: updated,
    });
    expect(wasEdited(sub("2026-10-10T01:00:00.000004Z"))).toBe(false);
    expect(wasEdited(sub("2026-10-10T01:01:00Z"))).toBe(false);
    expect(wasEdited(sub("2026-10-10T01:01:01Z"))).toBe(true);
    expect(wasEdited(sub("garbage"))).toBe(false);
  });
});

describe("sync status", () => {
  it("picks the badge from configuration, last run and staleness", () => {
    expect(syncBadge(status({ configured: false }))).toEqual({
      label: "Not configured",
      kind: "gray",
    });
    expect(syncBadge(status({ last_run: null })).label).toBe("Never synced");
    expect(
      syncBadge(status({ last_run: run({ status: "FAILED" }), stale: true })),
    ).toEqual({ label: "Failed", kind: "danger" });
    expect(syncBadge(status({ stale: true }))).toEqual({
      label: "Out of date",
      kind: "warn",
    });
    expect(syncBadge(status())).toEqual({ label: "Up to date", kind: "ok" });
  });

  it("describes the auto-sync interval", () => {
    expect(autoSyncLabel(status({ enabled: false }))).toBe("Auto-sync off");
    expect(autoSyncLabel(status({ configured: false }))).toBe("Auto-sync off");
    expect(autoSyncLabel(status({ interval_minutes: 60 }))).toBe(
      "Auto-sync every hour",
    );
    expect(autoSyncLabel(status({ interval_minutes: 180 }))).toBe(
      "Auto-sync every 3 hours",
    );
    expect(autoSyncLabel(status({ interval_minutes: 45 }))).toBe(
      "Auto-sync every 45 minutes",
    );
  });

  it("summarises successful runs only", () => {
    expect(runSummary(run({ trigger: "MANUAL" }))).toBe(
      "Last run (manual): 3 fetched · 1 new · 2 updated · 0 removed",
    );
    expect(runSummary(run({ status: "FAILED" }))).toBeUndefined();
    expect(runSummary(null)).toBeUndefined();
    expect(runTriggerLabel({ trigger: "SCHEDULED" })).toBe("scheduled");
  });
});

describe("EOI answers", () => {
  it("offers yes/no, option and presence filters by question type", () => {
    expect(
      answerFilterOptions(question({ question_type: "yes_no" })).map(
        (o) => o.value,
      ),
    ).toEqual(["yes", "no", "unanswered"]);
    expect(
      answerFilterOptions(
        question({ question_type: "single_select", options: ["Kitchen"] }),
      ),
    ).toEqual([
      { value: "option:Kitchen", label: "Kitchen" },
      { value: "answered", label: "Answered" },
      { value: "unanswered", label: "No answer" },
    ]);
    expect(
      answerFilterOptions(question({ question_type: "long_text" })).map(
        (o) => o.label,
      ),
    ).toEqual(["Answered", "No answer"]);
  });

  it("builds sorted answer params and drops cleared filters", () => {
    expect(answerParams({ q2: "option:Kitchen", q1: "yes", q3: "" })).toEqual([
      "q1:yes",
      "q2:option:Kitchen",
    ]);
  });

  it("formats every answer value shape", () => {
    expect(formatAnswerValue(true)).toBe("Yes");
    expect(formatAnswerValue(false)).toBe("No");
    expect(formatAnswerValue(["Kitchen", "Parking"])).toBe("Kitchen, Parking");
    expect(formatAnswerValue("2027-03-01")).toBe("2027-03-01");
    expect(formatAnswerValue(undefined)).toBeNull();
    expect(formatAnswerValue(null)).toBeNull();
  });

  it("lists active questions in order, then answers to removed questions", () => {
    const questions = [
      question({ id: "q1", prompt: "Night shifts?" }),
      question({ id: "q2", prompt: "Retired, unanswered", active: false }),
      question({ id: "q3", prompt: "Retired, answered", active: false }),
      question({ id: "q4", prompt: "Unanswered" }),
    ];
    const entries = answerEntries(
      [
        { question_id: "q3", value: "kept" },
        { question_id: "q1", value: true },
        { question_id: "gone", value: "old" },
      ],
      questions,
    );
    expect(entries).toEqual([
      { id: "q1", prompt: "Night shifts?", value: true },
      { id: "q3", prompt: "Retired, answered", value: "kept" },
      { id: "q4", prompt: "Unanswered", value: undefined },
      { id: "gone", prompt: "Removed question", value: "old" },
    ]);
  });
});

describe("row labels", () => {
  it("shows age and gender after the name when known", () => {
    expect(ageGenderLabel({ age: 34, gender: "F" })).toBe("(34, F)");
    expect(ageGenderLabel({ age: 0, gender: null })).toBe("(0)");
    expect(ageGenderLabel({ age: null, gender: "M" })).toBe("(M)");
    expect(ageGenderLabel({ age: null, gender: null })).toBeNull();
  });

  it("falls back from the legacy ID to the ID on the form", () => {
    expect(legacyIdLabel(row())).toBe("ID 1234");
    expect(
      legacyIdLabel(
        row({
          legacy_sevadar_id: null,
          submission: {
            id: "s",
            external_reference_id: "99",
            initials: "AP",
            match_status: "INVALID_REFERENCE",
            access_active: true,
            remote_submitted_at: "2026-10-10T01:00:00Z",
            remote_updated_at: "2026-10-10T01:00:00Z",
          },
        }),
      ),
    ).toBe("ID 99");
    expect(legacyIdLabel(row({ legacy_sevadar_id: null }))).toBe(
      "No legacy ID",
    );
  });

  it("explains why a row is not an eligible sevadar", () => {
    expect(
      ineligibleNote({ sevadar_status: "On Break", display_name: "A" }, "X"),
    ).toBe("Sevadar is on break in SIMS");
    expect(
      ineligibleNote({ sevadar_status: "Blocked", display_name: "A" }, "X"),
    ).toBe("Sevadar is blocked in SIMS");
    expect(
      ineligibleNote(
        { sevadar_status: "Active", display_name: "A" },
        "Melbourne",
      ),
    ).toBe("Not an active Melbourne sevadar");
    expect(
      ineligibleNote({ sevadar_status: null, display_name: null }, "X"),
    ).toBe("Not linked to a SIMS sevadar you can see");
  });

  it("labels current and last tour seva", () => {
    const seva = {
      category: "Satsang",
      area: "Hall",
      sub_area: "Stage",
      role: "SEVADAR",
    };
    expect(sevaLabel(seva)).toBe("Satsang · Stage");
    expect(sevaLabel({ ...seva, sub_area: null })).toBe("Satsang · Hall");
    expect(
      sevaLabel({ category: null, area: null, sub_area: null, role: "X" }),
    ).toBe("Seva");
    expect(sevaPath(seva)).toBe("Satsang → Hall → Stage");

    expect(
      lastTourSevaView({
        event: "Master Tour Melbourne 2024",
        year: 2024,
        category: "Satsang",
        area: "Parking",
        sub_area: "Parking",
        role: "SEVADAR",
      }),
    ).toEqual({
      area: "Parking",
      sub: null,
      when: "2024 tour",
      title: "Master Tour Melbourne 2024 → Satsang → Parking → Parking",
    });
    // An undated tour shows its event name instead of a year.
    expect(
      lastTourSevaView({
        event: "Master Tour",
        year: null,
        category: "Property",
        area: null,
        sub_area: "Gate",
        role: "HEAD_SEVADAR",
      }),
    ).toMatchObject({ area: "Property", sub: "Gate", when: "Master Tour" });
  });

  it("reads match metadata, counts and coverage", () => {
    expect(matchMeta("CHECK_INITIALS").label).toBe("Check initials");
    expect(matchMeta("NEW_STATUS")).toEqual({
      label: "NEW_STATUS",
      kind: "gray",
      hint: "",
    });
    const counts = { all: 5, submitted: 3, not_submitted: 2 };
    expect(segmentCount(counts, "all")).toBe(5);
    expect(segmentCount(counts, "submitted")).toBe(3);
    expect(segmentCount(counts, "not_submitted")).toBe(2);
    expect(
      coveragePercent({ area: "Hall", total: 3, submitted: 2, missing: 1 }),
    ).toBe(67);
    expect(
      coveragePercent({ area: "Hall", total: 0, submitted: 0, missing: 0 }),
    ).toBe(0);
  });
});
