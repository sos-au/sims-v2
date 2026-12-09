import { expect, it } from "vitest";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import {
  AGE_BAND_LABELS,
  computeAreaGenderProjection,
  computeTeamBreakdown,
  currentPlacementApplicant,
} from "./team-breakdown";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Placement = TourAllocationWorkspace["assignments"][number];

function candidate(
  submission_id: string,
  sevadar_id: string | null,
  gender?: Candidate["gender"],
  age?: number | null,
): Candidate {
  return {
    submission_id,
    sevadar_id,
    gender,
    age,
    display_name: "Same name",
    source_centre_id: "centre",
    source_centre_name: "Centre",
    identity_mode: sevadar_id ? "verified" : "guest",
    external_reference_id: null,
    availability: "yes",
    unavailable_dates: [],
  };
}

function placement(
  submission_id: string,
  sevadar_id: string | null,
  target_id = "hall",
  eligible = true,
): Placement {
  return {
    id: submission_id + "/" + target_id,
    submission_id,
    sevadar_id,
    target_id,
    eligible,
    target_label: target_id,
    display_name: "Same name",
    source_centre_name: "Centre",
    notes: "",
    role: "SEVADAR",
    version: 1,
  };
}

const byId = (...rows: Candidate[]) =>
  new Map(rows.map((row) => [row.submission_id, row]));

it("counts people once across areas, without merging same-name guests or colliding identifiers", () => {
  const candidates = byId(candidate("e1", "p1", "F", 31));
  const placements = [
    placement("old-eoi", "p1", "parking", false),
    placement("e1", "p1"),
    placement("e1", "p1", "parking"),
    placement("p1", null),
    placement("p1", null, "parking"),
    placement("other-guest", null, "parking"),
  ];
  for (const order of [placements, [...placements].reverse()]) {
    expect(computeTeamBreakdown(order, candidates, "")).toEqual({
      people: 3,
      female: 1,
      male: 0,
      unknownGender: 2,
      ages: [0, 0, 1, 0, 0, 0],
      unknownAge: 2,
    });
    expect(computeTeamBreakdown(order, candidates, "hall").people).toBe(2);
  }
});

it("uses only an eligible, current matched profile within the selected area", () => {
  const currentGuest = candidate("guest", null, "F", 46);
  const candidates = byId(
    currentGuest,
    candidate("revoked", "p2", "M", 41),
    candidate("changed", "new", "F", 23),
    candidate("other-eoi", "p4", "F", 38),
    candidate("unreadable", "p5", null, null),
    candidate("valid", "p1", "M", 59),
  );
  const placements = [
    placement("guest", null),
    placement("revoked", "p2", "hall", false),
    placement("changed", "original"),
    placement("outdated", "p4"),
    placement("unreadable", "p5"),
    placement("old", "p1"),
    placement("valid", "p1", "parking"),
  ];
  expect(currentPlacementApplicant(placements[0], candidates)).toBe(
    currentGuest,
  );
  expect(computeTeamBreakdown(placements, candidates, "hall")).toEqual({
    people: 6,
    female: 0,
    male: 0,
    unknownGender: 6,
    ages: [0, 0, 0, 0, 0, 0],
    unknownAge: 6,
  });
  expect(computeTeamBreakdown(placements, candidates, "")).toEqual({
    people: 6,
    female: 0,
    male: 1,
    unknownGender: 5,
    ages: [0, 0, 0, 0, 1, 0],
    unknownAge: 5,
  });
});

it("bins age at the Rotation boundaries, separately from gender availability", () => {
  const ages = [0, 24, 25, 29, 30, 39, 40, 49, 50, 59, 60, 84, null, -1];
  const rows = ages.map((age, i) =>
    candidate(String(i), String(i), age == null ? "F" : null, age),
  );
  expect(AGE_BAND_LABELS).toEqual([
    "Under 25",
    "25–29",
    "30–39",
    "40–49",
    "50–59",
    "60+",
  ]);
  expect(
    computeTeamBreakdown(
      rows.map((r) => placement(r.submission_id, r.sevadar_id)),
      byId(...rows),
      "",
    ),
  ).toEqual({
    people: ages.length,
    female: 1,
    male: 0,
    unknownGender: ages.length - 1,
    ages: [2, 2, 2, 2, 2, 2],
    unknownAge: 2,
  });
});

it("keeps archived people with unknown demographics and empty areas at zero", () => {
  const saved = [placement("only", "archived", "hall", false)];
  expect(computeTeamBreakdown(saved, byId(), "")).toEqual({
    people: 1,
    female: 0,
    male: 0,
    unknownGender: 1,
    ages: [0, 0, 0, 0, 0, 0],
    unknownAge: 1,
  });
  expect(computeTeamBreakdown(saved, byId(), "empty")).toEqual({
    people: 0,
    female: 0,
    male: 0,
    unknownGender: 0,
    ages: [0, 0, 0, 0, 0, 0],
    unknownAge: 0,
  });
});

it("previews new people in the chosen area once, including unknowns, ignoring missing picks", () => {
  const candidates = byId(
    candidate("already", "saved", "F"),
    candidate("same-person", "saved", "F"),
    candidate("from-other-area", "other", "M"),
    candidate("unmatched", null, "F"),
    candidate("hidden", "no-data", null),
    candidate("new", "new-person", "F"),
    candidate("new-again", "new-person", "F"),
  );
  const assignments = [
    placement("already", "saved"),
    placement("from-other-area", "other", "parking"),
  ];
  expect(
    computeAreaGenderProjection(assignments, candidates, "hall", [
      "already",
      "same-person",
      "from-other-area",
      "unmatched",
      "unmatched",
      "hidden",
      "new",
      "new-again",
      "not-in-roster",
    ]),
  ).toEqual({
    before: { female: 1, male: 0, unknownGender: 0 },
    after: { female: 2, male: 1, unknownGender: 2 },
  });
});

it("never reclassifies a saved unknown on selection, even for rematched EOIs", () => {
  const candidates = byId(
    candidate("relinked", "new-profile", "F"),
    candidate("current", "same-profile", "M"),
  );
  const assignments = [
    placement("relinked", null),
    placement("old", "same-profile", "hall", false),
  ];
  const counts = { female: 0, male: 0, unknownGender: 2 };
  expect(
    computeAreaGenderProjection(assignments, candidates, "hall", [
      "relinked",
      "current",
    ]),
  ).toEqual({
    before: counts,
    after: counts,
  });
});

it("leaves the current counts unchanged for an empty selection and requires a target for projections", () => {
  const candidates = byId(candidate("e1", "p1", "F"));
  const assignments = [placement("e1", "p1")];
  const saved = { female: 1, male: 0, unknownGender: 0 };
  const empty = { female: 0, male: 0, unknownGender: 0 };
  expect(
    computeAreaGenderProjection(assignments, candidates, "hall", []),
  ).toEqual({ before: saved, after: saved });
  expect(
    computeAreaGenderProjection(assignments, candidates, "", ["e1"]),
  ).toEqual({ before: empty, after: empty });
});
