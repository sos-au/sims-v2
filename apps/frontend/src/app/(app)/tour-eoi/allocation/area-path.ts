// Normalise the legacy display path for browsing / search. For sub-area labels
// use allocationSubAreaName: a spaced slash can also occur within a name.
export function allocationAreaPath(label: string) {
  const parts = label
    .split(" / ")
    .map((p) => p.trim())
    .filter(Boolean)
    .filter((part, i, path) => i === 0 || part !== path[i - 1]);
  return {
    path: parts.join(" / ") || label,
    name: parts.at(-1) || label,
    parent: parts.slice(0, -1).join(" / "),
  };
}

/** Older servers sent category / area [/ sub-area] as one display string.
 * Once those two levels are consumed, any further slashes belong to the name.
 */
export function allocationSubAreaName(
  label: string,
  subAreaName?: string | null,
) {
  if (subAreaName?.trim()) return subAreaName.trim();
  const [category, area, ...subArea] = label.split(" / ");
  return subArea.join(" / ").trim() || area?.trim() || category.trim();
}

type AreaTarget = { id: string; label: string; sub_area_name?: string | null };
type SavedTarget = {
  target_id: string;
  target_label: string;
  sub_area_name?: string | null;
};

/** Filter by the saved target ID, not by a leaf name that may be shared. */
export function allocationSubAreaOptions(
  targets: readonly AreaTarget[],
  assignments: readonly SavedTarget[] = [],
): [string, string][] {
  const entries = new Map<
    string,
    { name: string; parent: string; retired: boolean }
  >();
  const nameCounts = new Map<string, number>();
  function add(
    id: string,
    label: string,
    leaf: string | null | undefined,
    retired: boolean,
  ) {
    if (entries.has(id)) return;
    const name = allocationSubAreaName(label, leaf);
    const suffix = " / " + name;
    const parent = label.endsWith(suffix) ? label.slice(0, -suffix.length) : "";
    entries.set(id, { name, parent, retired });
    nameCounts.set(name, (nameCounts.get(name) ?? 0) + 1);
  }
  for (const t of targets) add(t.id, t.label, t.sub_area_name, false);
  for (const a of assignments)
    add(a.target_id, a.target_label, a.sub_area_name, true);
  return Array.from(
    entries,
    ([id, { name, parent, retired }]): [string, string] => [
      id,
      name +
        (parent && (nameCounts.get(name) ?? 0) > 1 ? ` (${parent})` : "") +
        (retired ? " (retired)" : ""),
    ],
  ).sort((a, b) => a[1].localeCompare(b[1]));
}
