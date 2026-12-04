import type { UserRoleAssignment } from "@/lib/api-types";

export type CentreMark = "has" | "new" | "remove";

export interface HeldCentres {
  all: boolean;
  ids: string[];
}

export interface CentreDiff {
  add: string[];
  remove: string[];
  hasHeld: boolean;
  allToCentres: boolean;
  changed: boolean;
}

export const MARK_TEXT: Record<CentreMark, string> = {
  has: "Has it now",
  new: "New",
  remove: "Will be removed",
};

/** Grants of one role that are not revoked and not expired (active or scheduled). */
export function heldCentres(
  assignments: UserRoleAssignment[] | undefined,
  roleId: string,
  now: number,
): HeldCentres {
  const held: HeldCentres = { all: false, ids: [] };
  for (const item of assignments ?? []) {
    if (item.role_id !== roleId || item.revoked_at) continue;
    if (item.expires_at && new Date(item.expires_at).getTime() <= now) continue;
    if (item.all_centres) held.all = true;
    else if (item.centre_id) held.ids.push(item.centre_id);
  }
  return held;
}

export function diffCentres(args: {
  held: HeldCentres;
  allChosen: boolean;
  selectedIds: string[];
  availableIds: string[];
}): CentreDiff {
  const { held, allChosen, availableIds } = args;
  const allToCentres = held.all && !allChosen;
  const heldSet = allToCentres
    ? []
    : held.all
      ? availableIds
      : availableIds.filter((id) => held.ids.includes(id));
  const selSet = allChosen ? availableIds : args.selectedIds;
  const add = selSet.filter((id) => !heldSet.includes(id));
  const remove = heldSet.filter((id) => !selSet.includes(id));
  const hasHeld = held.all || heldSet.length > 0;
  const formChange = hasHeld && held.all !== allChosen;
  return {
    add,
    remove,
    hasHeld,
    allToCentres,
    changed: add.length > 0 || remove.length > 0 || formChange,
  };
}

export function centreMark(
  diff: CentreDiff,
  held: HeldCentres,
  selected: boolean,
  centreId: string,
): CentreMark | undefined {
  if (!diff.hasHeld) return undefined;
  if (diff.allToCentres) return selected ? "new" : "remove";
  const wasHeld = held.all || held.ids.includes(centreId);
  if (wasHeld) return selected ? "has" : "remove";
  return selected ? "new" : undefined;
}

function plural(n: number) {
  return `${n} ${n === 1 ? "centre" : "centres"}`;
}

export function editLabel(
  diff: CentreDiff,
  allChosen: boolean,
  heldAll: boolean,
  selectedCount: number,
): string {
  if (!diff.changed) return "No changes";
  const { add, remove } = diff;
  if (diff.allToCentres) {
    if (add.length === 0) return "Remove all-centres access";
    return `Save: add ${plural(add.length)}, remove all-centres access`;
  }
  if (add.length > 0 && remove.length > 0) {
    return `Save: add ${plural(add.length)}, remove ${plural(remove.length)}`;
  }
  if (remove.length > 0 && add.length === 0 && !allChosen) {
    return `Remove role at ${plural(remove.length)}`;
  }
  if (allChosen && !heldAll) return "Give role at all centres";
  return `Give role at ${plural(add.length || selectedCount)}`;
}

function nameList(items: UserRoleAssignment[], allText = "all centres") {
  return items
    .map((item) =>
      item.is_national
        ? "national access"
        : item.all_centres
          ? allText
          : (item.centre_name ?? "a centre"),
    )
    .join(", ");
}

export function savedMessage(
  roleLabel: string,
  userName: string,
  result: { granted: UserRoleAssignment[]; revoked: UserRoleAssignment[] },
): string {
  const parts: string[] = [];
  if (result.granted.length > 0) {
    parts.push(`Added: ${nameList(result.granted)}.`);
  }
  if (result.revoked.length > 0) {
    parts.push(`Removed: ${nameList(result.revoked, "all-centres access")}.`);
  }
  if (parts.length === 0) return `${roleLabel} for ${userName}: no changes.`;
  return `${roleLabel} updated for ${userName}. ${parts.join(" ")}`;
}
