import type { FamilyItem } from "@/lib/api-types";

/** Friendly household title derived from a surname (Households tab style). */
export function familyFriendlyName(surname: string | null | undefined): string {
  const trimmed = (surname ?? "").trim();
  return trimmed ? `${trimmed} family` : "Unnamed family";
}

/** First non-empty last name among members (same rule as Households cards). */
export function surnameFromMembers(
  members: ReadonlyArray<{ last_name?: string | null }>,
): string | null {
  return members.find((m) => (m.last_name ?? "").trim())?.last_name ?? null;
}

/**
 * Operator-facing household label: friendly surname title plus canonical FAM
 * human ref when available (e.g. "Rana family · FAM-HBA-000002").
 */
export function householdDisplayLabel(opts: {
  surname?: string | null;
  humanRef?: string | null;
}): string | null {
  const ref = (opts.humanRef ?? "").trim() || null;
  const surname = (opts.surname ?? "").trim() || null;
  if (!ref && !surname) return null;
  if (!surname) return ref;
  const friendly = familyFriendlyName(surname);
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
