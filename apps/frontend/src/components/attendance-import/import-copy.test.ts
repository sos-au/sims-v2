import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setDisplayTimeZone } from "@/lib/utils";
import {
  actionResultText,
  alreadyInSimsText,
  deleteReasonLabel,
  matchButtonText,
  reasonText,
  reasonsText,
  skipReasonText,
  skippedText,
  stateLabel,
  uploadSummaryText,
  warningText,
} from "./import-copy";

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));
afterEach(() => setDisplayTimeZone(null));

const NO_CODES = /[a-z]+_[a-z_]+|%|\d\.\d/;

describe("import copy", () => {
  it("names each signal in plain words", () => {
    expect(reasonText("mobile_exact")).toBe("Same mobile");
    expect(reasonText("email_exact")).toBe("Same email");
    expect(reasonText("first_name_exact")).toBe("Same first name");
    expect(reasonText("last_name_exact")).toBe("Same last name");
    expect(reasonText("full_name_similar")).toBe("Similar name");
    expect(
      reasonsText(["first_name_similar:0.80", "full_name_similar:0.92"]),
    ).toEqual(["Similar name"]);
    expect(reasonText("full_name_similar:1.00")).toBe("Similar name");
    expect(
      reasonsText([
        "first_name_exact",
        "last_name_exact",
        "full_name_similar:1.00",
      ]),
    ).toEqual(["Same first name", "Same last name"]);
  });

  it("labels the five delete reasons", () => {
    expect(
      ["CONTRACTOR", "DELIVERY", "VISITOR", "TEST_OR_JUNK", "OTHER"].map(
        deleteReasonLabel,
      ),
    ).toEqual([
      "Contractor",
      "Delivery",
      "Visitor (not a sevadar)",
      "Test or junk entry",
      "Other",
    ]);
  });

  it("writes the match results exactly", () => {
    const match = { kind: "MATCH_PERSON", counts: { matched: 47 } };
    expect(actionResultText(match, "Rajesh Kumar")).toBe(
      "Matched 47 check-ins to Rajesh Kumar.",
    );
    expect(
      actionResultText(
        { kind: "MATCH_PERSON", counts: { matched: 45, already_recorded: 2 } },
        "Rajesh Kumar",
      ),
    ).toBe(
      "Matched 45 check-ins to Rajesh Kumar. 2 were already in SIMS, so nothing was added for them.",
    );
  });

  it("never says an undone delete brings a match back", () => {
    const text = actionResultText(
      { kind: "UNDO_ACTION", counts: { restored: 3 } },
      null,
    );
    expect(text).toBe("3 check-ins are back in the queue to review.");
    expect(text).not.toMatch(/match/i);
  });

  it("writes the upload result sentence exactly", () => {
    expect(
      uploadSummaryText({
        rows_in_file: 5000,
        added: 4200,
        already_in_sims: 600,
        already_in_queue: 150,
        duplicates_in_file: 50,
        unreadable: 0,
      }),
    ).toBe(
      "5,000 check-ins in the file. 4,200 added to the queue. 600 already in SIMS. 150 already in the queue. 50 repeated inside the file. 0 could not be read.",
    );
  });

  it("turns every skip reason into a sentence with no code", () => {
    const reasons = [
      "changed",
      "wrong_state",
      "attendance_changed",
      "not_in_person",
      "target_not_in_centre",
      "not_clear",
      "duplicate_event",
    ] as const;
    for (const reason of reasons) {
      expect(skipReasonText(reason)).not.toMatch(NO_CODES);
      expect(skipReasonText(reason, 3)).toMatch(/^3 check-ins /);
    }
    expect(skipReasonText("changed")).toBe(
      "This check-in changed after you opened it. The screen now shows the latest version.",
    );
    expect(
      skippedText([
        { record_id: "a", reason: "changed" },
        { record_id: "b", reason: "changed" },
      ]),
    ).toBe(
      "2 check-ins changed after you opened them. The screen now shows the latest version.",
    );
  });

  it("turns every warning code into plain words", () => {
    const codes = [
      "missing_checkin_time",
      "invalid_checkin_time",
      "nonexistent_local_time",
      "missing_first_name",
      "missing_last_name",
      "missing_mobile",
      "unreadable_mobile",
      "centre_location_mismatch",
      "invalid_checkout_time",
      "checkout_before_checkin",
      "ambiguous_dst_checkin",
      "ambiguous_dst_checkout",
      "conflicting_duplicate_in_file",
      "missing_source_id",
      "something_new",
    ];
    for (const code of codes) {
      expect(warningText(code)).not.toMatch(NO_CODES);
    }
    expect(
      warningText("ambiguous_dst_checkin", {
        event_time: "2026-04-04T15:30:00",
        event_end_time: null,
      }),
    ).toBe(
      "Time falls in the hour repeated when daylight saving ended. SIMS used the first 02:30 am.",
    );
  });

  it("states each record status in words", () => {
    const base = {
      likely_contractor: false,
      matched_sevadar: null,
      delete_reason: null,
      event_time: null,
    };
    expect(stateLabel({ ...base, state: "SUGGESTIONS_READY" })).toBe(
      "To review",
    );
    expect(
      stateLabel({ ...base, state: "UNMATCHED", likely_contractor: true }),
    ).toBe("Likely contractor");
    expect(
      stateLabel({
        ...base,
        state: "PUBLISHED",
        matched_sevadar: {
          id: "s",
          display_name: "Rajesh Kumar",
          status: "Active",
        },
      }),
    ).toBe("Matched to Rajesh Kumar");
    expect(stateLabel({ ...base, state: "ALREADY_RECORDED" })).toBe(
      "Already in SIMS",
    );
    expect(
      stateLabel({ ...base, state: "REJECTED", delete_reason: "CONTRACTOR" }),
    ).toBe("Deleted: Contractor");
    expect(stateLabel({ ...base, state: "INVALID" })).toBe("Can't be read");
  });

  it("writes the already-in-SIMS status with the shared formatters", () => {
    expect(alreadyInSimsText("Rajesh Kumar", "2022-03-04T22:04:00")).toBe(
      "Already in SIMS: Rajesh Kumar already has this check-in (05 Mar 2022, 09:04 am). Nothing was added.",
    );
  });

  it("names the primary match action", () => {
    expect(matchButtonText(47, "Rajesh Kumar")).toBe(
      "Match all 47 check-ins to Rajesh Kumar",
    );
    expect(matchButtonText(1, "Rajesh Kumar")).toBe(
      "Match this check-in to Rajesh Kumar",
    );
  });
});
