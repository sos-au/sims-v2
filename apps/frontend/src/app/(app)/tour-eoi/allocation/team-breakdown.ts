import type { TourAllocationWorkspace } from "@/lib/api-types";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Placement = TourAllocationWorkspace["assignments"][number];

const ageBands = [
  { label: "Under 25", until: 25 },
  { label: "25–29", until: 30 },
  { label: "30–39", until: 40 },
  { label: "40–49", until: 50 },
  { label: "50–59", until: 60 },
  { label: "60+", until: Infinity },
] as const;
export const AGE_BAND_LABELS = ageBands.map((band) => band.label);

export type TeamBreakdown = {
  people: number;
  female: number;
  male: number;
  unknownGender: number;
  /** Counts in AGE_BAND_LABELS order. */
  ages: number[];
  unknownAge: number;
};

export function currentPlacementApplicant(
  placement: Placement,
  candidateById: ReadonlyMap<string, Candidate>,
): Candidate | undefined {
  if (!placement.eligible) return undefined;
  const candidate = candidateById.get(placement.submission_id);
  return candidate?.submission_id === placement.submission_id &&
    candidate.sevadar_id === placement.sevadar_id
    ? candidate
    : undefined;
}

type GenderCounts = Pick<TeamBreakdown, "female" | "male" | "unknownGender">;

function personKey(row: Candidate | Placement) {
  // A guest submission and a SIMS profile are different identity namespaces.
  return row.sevadar_id
    ? `person:${row.sevadar_id}`
    : `guest:${row.submission_id}`;
}

function genderBucket(gender: Candidate["gender"]): keyof GenderCounts {
  return gender === "F" ? "female" : gender === "M" ? "male" : "unknownGender";
}

function savedTeam(
  assignments: readonly Placement[],
  candidateById: ReadonlyMap<string, Candidate>,
  targetId: string,
) {
  const people = new Map<string, Pick<Candidate, "gender" | "age">>();
  const submissions = new Set<string>();
  for (const placement of assignments) {
    if (targetId && placement.target_id !== targetId) continue;
    submissions.add(placement.submission_id);
    const key = personKey(placement);
    const demographics = people.get(key) ?? {};
    const candidate = currentPlacementApplicant(placement, candidateById);
    // These optional fields are supplied only from a readable matched profile.
    // Multiple placements for one person can include an obsolete EOI; it must
    // neither contribute demographic data nor overwrite a current match.
    if (candidate?.sevadar_id) {
      demographics.gender ??= candidate.gender;
      const age = candidate.age;
      if (age != null && Number.isInteger(age) && age >= 0) {
        demographics.age ??= age;
      }
    }
    people.set(key, demographics);
  }
  return { people, submissions };
}

/** A saved team counts people, not placements, even across several areas. */
export function computeTeamBreakdown(
  assignments: readonly Placement[],
  candidateById: ReadonlyMap<string, Candidate>,
  targetId: string,
): TeamBreakdown {
  const { people } = savedTeam(assignments, candidateById, targetId);
  const result: TeamBreakdown = {
    people: people.size,
    female: 0,
    male: 0,
    unknownGender: 0,
    ages: ageBands.map(() => 0),
    unknownAge: 0,
  };
  for (const { gender, age } of people.values()) {
    result[genderBucket(gender)]++;
    if (age == null) result.unknownAge++;
    else result.ages[ageBands.findIndex((band) => age < band.until)]++;
  }
  return result;
}

/** Preview adding selected applicants; do not reclassify any saved team member. */
export function computeAreaGenderProjection(
  assignments: readonly Placement[],
  candidateById: ReadonlyMap<string, Candidate>,
  targetId: string,
  pickedSubmissionIds: readonly string[],
): { before: GenderCounts; after: GenderCounts } {
  const before = { female: 0, male: 0, unknownGender: 0 };
  if (!targetId) return { before, after: { ...before } };
  const { people, submissions } = savedTeam(
    assignments,
    candidateById,
    targetId,
  );
  for (const { gender } of people.values()) before[genderBucket(gender)]++;

  const additions = new Map<string, Candidate["gender"]>();
  for (const id of pickedSubmissionIds) {
    const candidate = candidateById.get(id);
    if (!candidate || candidate.submission_id !== id || submissions.has(id))
      continue;
    const key = personKey(candidate);
    if (!people.has(key)) {
      additions.set(
        key,
        additions.get(key) ?? (candidate.sevadar_id ? candidate.gender : null),
      );
    }
  }
  const after = { ...before };
  for (const gender of additions.values()) after[genderBucket(gender)]++;
  return { before, after };
}
