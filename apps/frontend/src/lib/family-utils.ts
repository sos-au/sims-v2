import type { FamilyItem } from "@/lib/api-types";

/** Friendly household title derived from a surname (Households tab style). */
export function familyFriendlyName(
  surname: string | null | undefined,
): string {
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
