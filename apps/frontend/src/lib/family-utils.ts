import type { FamilyItem } from "@/lib/api-types";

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
