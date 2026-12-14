import type { TourAllocationWorkspace } from "@/lib/api-types";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Seva = NonNullable<Candidate["existing_seva"]>[number];
export const missingAreaLabel = "Area not recorded";

export function currentSeva(c: Candidate) {
  return c.sevadar_id ? (c.existing_seva ?? null) : null;
}

function sevaType(seva: Seva) {
  const category = seva.category?.trim();
  switch (category?.toLowerCase()) {
    case "satsang":
    case "sunday":
    case "sunday satsang":
      return "Sunday";
    case "property":
      return "Property";
    default:
      return category;
  }
}

export function matchesSevaType(type: string, candidate?: Candidate) {
  if (!type) return true;
  if (!candidate) return false;
  if (type === "Pool") return matchesCurrentSeva(candidate, "none", "");
  return currentSeva(candidate)?.some((s) => sevaType(s) === type) ?? false;
}

function labelWithCategory(name: string, seva: Seva) {
  const category = sevaType(seva);
  return category ? name + " (" + category + ")" : name;
}

function parentLabel(s: Seva) {
  return labelWithCategory(s.area?.trim() || missingAreaLabel, s);
}

export function currentSevaDisplay(s: Seva) {
  return labelWithCategory(
    s.sub_area?.trim() || s.area?.trim() || missingAreaLabel,
    s,
  );
}

function leafKey(parent: string, leaf: string) {
  return JSON.stringify([parent, leaf]);
}

export function currentSevaGroups(candidates: readonly Candidate[]) {
  const groups = new Map<
    string,
    { leaves: Set<string>; distinct: boolean; unspecified: boolean }
  >();
  for (const candidate of candidates) {
    for (const s of currentSeva(candidate) ?? []) {
      const parent = parentLabel(s);
      let group = groups.get(parent);
      if (!group) {
        group = { leaves: new Set(), distinct: false, unspecified: false };
        groups.set(parent, group);
      }
      const leaf = s.sub_area?.trim();
      if (leaf) {
        group.leaves.add(leaf);
        if (leaf.toLowerCase() !== s.area?.trim().toLowerCase())
          group.distinct = true;
      } else {
        group.unspecified = true;
      }
    }
  }
  return [...groups]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([parent, { leaves, distinct, unspecified }]) => ({
      parent,
      value: "area:" + parent,
      // A lone sub-area identical to its parent offers no narrower choice,
      // unless other records in this area have no sub-area recorded.
      refinable:
        leaves.size > 0 && (distinct || unspecified || leaves.size > 1),
      options: [...leaves]
        .sort((a, b) => a.localeCompare(b))
        .map((label) => ({ label, value: leafKey(parent, label) })),
    }));
}

export function matchesCurrentSeva(c: Candidate, parent: string, leaf: string) {
  if (!parent && !leaf) return true;
  const recorded = currentSeva(c);
  if (parent === "unmatched") return !leaf && !c.sevadar_id;
  if (parent === "unavailable") return !leaf && recorded === null;
  if (recorded === null) return false;
  if (parent === "none") return !leaf && !recorded.length;
  return recorded.some((s) => {
    const group = parentLabel(s);
    const name = s.sub_area?.trim();
    return (
      (!parent || parent === "area:" + group) &&
      (!leaf || (!!name && leaf === leafKey(group, name)))
    );
  });
}
