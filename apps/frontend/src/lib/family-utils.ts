import type { FamilyItem } from "@/lib/api-types";

/** Join surnames the way a person would read them aloud.
 *
 * One stands alone, two take "&", and more take commas with "&" before the
 * last: "Somal", "Somal & Singh", "Somal, Singh & Kaur".
 */
export function joinSurnames(surnames: ReadonlyArray<string>): string {
  if (surnames.length <= 1) return surnames[0] ?? "";
  const head = surnames.slice(0, -1);
  const last = surnames[surnames.length - 1];
  return `${head.join(", ")} & ${last}`;
}

/** Friendly household title derived from one or more surnames.
 *
 * A household can hold more than one surname, so every distinct name is
 * named rather than whichever member happened to come back first.
 */
export function familyFriendlyName(
  surname: string | ReadonlyArray<string> | null | undefined,
): string {
  const names = (typeof surname === "string" ? [surname] : (surname ?? []))
    .map((name) => (name ?? "").trim())
    .filter(Boolean);
  const joined = joinSurnames(names);
  return joined ? `${joined} family` : "Unnamed family";
}

/** Distinct last names among members, in the order they appear.
 *
 * Compared case-insensitively — the same family is often entered with
 * inconsistent capitalisation — keeping the first spelling seen.
 */
export function surnamesFromMembers(
  members: ReadonlyArray<{ last_name?: string | null }>,
): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const member of members) {
    const name = (member.last_name ?? "").trim();
    if (!name) continue;
    const key = name.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    names.push(name);
  }
  return names;
}

/** First non-empty last name among members. */
export function surnameFromMembers(
  members: ReadonlyArray<{ last_name?: string | null }>,
): string | null {
  return surnamesFromMembers(members)[0] ?? null;
}

/**
 * Operator-facing household label: friendly surname title plus canonical FAM
 * human ref when available (e.g. "Rana family · FAM-HBA-000002").
 */
export function householdDisplayLabel(opts: {
  surname?: string | ReadonlyArray<string> | null;
  humanRef?: string | null;
}): string | null {
  const ref = (opts.humanRef ?? "").trim() || null;
  const names = (
    typeof opts.surname === "string" ? [opts.surname] : (opts.surname ?? [])
  )
    .map((name) => (name ?? "").trim())
    .filter(Boolean);
  if (!ref && names.length === 0) return null;
  if (names.length === 0) return ref;
  const friendly = familyFriendlyName(names);
  return ref ? `${friendly} · ${ref}` : friendly;
}

export function familyOptionLabel(family: FamilyItem): string {
  const memberNames = family.sangats
    .map((member) =>
      [member.first_name, member.last_name].filter(Boolean).join(" "),
    )
    .filter(Boolean)
    .join(", ");
  const household = memberNames || "Unnamed family";
  const suburb = family.suburb || "No suburb";
  const reference = family.human_ref ? ` · ${family.human_ref}` : "";
  return `${household} · ${suburb} · ${family.sangat_count} member(s)${reference}`;
}

/** Build a FamilyItem snapshot from sangat detail for picker display. */
export function familyItemFromSangat(sangat: {
  id: string;
  family_id?: string | null;
  family_label?: string | null;
  suburb?: string | null;
  postcode?: string | null;
  centre_id?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  human_ref?: string | null;
  household: ReadonlyArray<{
    id: string;
    first_name?: string | null;
    last_name?: string | null;
    mobile?: string | null;
    is_sevadar?: boolean;
    sevadar_id?: string | null;
    human_ref?: string | null;
    relationship?: string | null;
  }>;
}): FamilyItem | null {
  if (!sangat.family_id) return null;
  const members = [
    {
      id: sangat.id,
      first_name: sangat.first_name,
      last_name: sangat.last_name,
      mobile: null,
      is_sevadar: false,
      sevadar_id: null,
      human_ref: sangat.human_ref ?? null,
      relationship: null,
    },
    ...sangat.household.map((member) => ({
      id: member.id,
      first_name: member.first_name,
      last_name: member.last_name,
      mobile: member.mobile ?? null,
      is_sevadar: member.is_sevadar ?? false,
      sevadar_id: member.sevadar_id ?? null,
      human_ref: member.human_ref ?? null,
      relationship: member.relationship ?? null,
    })),
  ];
  return {
    id: sangat.family_id,
    centre_id: sangat.centre_id,
    human_ref: sangat.family_label,
    suburb: sangat.suburb,
    postcode: sangat.postcode ?? null,
    sangat_count: members.length,
    sevadar_count: members.filter((member) => member.is_sevadar).length,
    sangats: members,
  };
}
