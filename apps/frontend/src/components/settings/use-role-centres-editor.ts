"use client";

import * as React from "react";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import type {
  RoleCatalogueItem,
  RoleCentreRef,
  UserRoleAssignment,
} from "@/lib/api-types";
import {
  diffCentres,
  editLabel,
  heldCentres,
  type CentreDiff,
} from "./role-centres";

function chosenCentreIds(args: {
  needsCentre: boolean;
  ownerCentreId: string | null;
  allCentresChosen: boolean;
  availableCentres: RoleCentreRef[];
  unticked: string[];
}) {
  if (!args.needsCentre || args.allCentresChosen) return [];
  if (args.ownerCentreId) return [args.ownerCentreId];
  return args.availableCentres
    .map((item) => item.id)
    .filter((id) => !args.unticked.includes(id));
}

function submitLabel(args: {
  needsCentre: boolean;
  ownerCentreId: string | null;
  allCentresChosen: boolean;
  count: number;
  diff: CentreDiff | null;
  heldAll: boolean;
}) {
  if (!args.needsCentre) return "Assign role";
  if (args.diff?.hasHeld) {
    return editLabel(
      args.diff,
      args.allCentresChosen,
      args.heldAll,
      args.count,
    );
  }
  if (args.allCentresChosen) return "Give role at all centres";
  const n = args.ownerCentreId ? 1 : args.count;
  return `Give role at ${n} ${n === 1 ? "centre" : "centres"}`;
}

type EditorInputs = {
  assignments: UserRoleAssignment[] | undefined;
  assignableRoles: RoleCatalogueItem[];
  centres: RoleCentreRef[];
  assignableCentreIds: string[];
  now: number;
};

function useCanGiveAll() {
  const { isNational, user: me } = useCurrentUser();
  return isNational && (me?.national_permissions ?? []).includes("role.assign");
}

function deriveCentres(args: {
  selectedRole: RoleCatalogueItem | undefined;
  roleId: string;
  availableCentres: RoleCentreRef[];
  canGiveAll: boolean;
  allCentres: boolean;
  unticked: string[];
  assignments: UserRoleAssignment[] | undefined;
  now: number;
}) {
  const { selectedRole, availableCentres, canGiveAll } = args;
  const ownerCentreId = selectedRole?.owner_centre_id ?? null;
  const ownerCentre = availableCentres.find(
    (item) => item.id === ownerCentreId,
  );
  const needsCentre = selectedRole ? !selectedRole.is_national : false;
  const editMode = needsCentre && !ownerCentreId;
  const held = heldCentres(args.assignments, args.roleId, args.now);
  const allCentresChosen =
    needsCentre && !ownerCentreId && canGiveAll && args.allCentres;
  const centreIds = chosenCentreIds({
    needsCentre,
    ownerCentreId,
    allCentresChosen,
    availableCentres,
    unticked: args.unticked,
  });
  const centreOk =
    !needsCentre ||
    allCentresChosen ||
    (ownerCentreId ? !!ownerCentre : centreIds.length > 0);
  const heldAll = canGiveAll && held.all;
  const diff = editMode
    ? diffCentres({
        held: { all: heldAll, ids: held.ids },
        allChosen: allCentresChosen,
        selectedIds: centreIds,
        availableIds: availableCentres.map((item) => item.id),
      })
    : null;
  return {
    ownerCentreId,
    ownerCentre,
    needsCentre,
    editMode,
    held,
    heldAll,
    allCentresChosen,
    centreIds,
    centreOk,
    diff,
  };
}

function withLabel<
  T extends {
    needsCentre: boolean;
    ownerCentreId: string | null;
    allCentresChosen: boolean;
    centreIds: string[];
    diff: CentreDiff | null;
    heldAll: boolean;
  },
>(d: T) {
  return {
    ...d,
    noChange: d.diff !== null && !d.diff.changed,
    buttonLabel: submitLabel({
      needsCentre: d.needsCentre,
      ownerCentreId: d.ownerCentreId,
      allCentresChosen: d.allCentresChosen,
      count: d.centreIds.length,
      diff: d.diff,
      heldAll: d.heldAll,
    }),
  };
}

/** Ticks to show when a role is chosen, or null to leave them as they are. */
function ticksForRole(args: {
  next: RoleCatalogueItem | undefined;
  current: { all: boolean; ids: string[] };
  canGiveAll: boolean;
  prefilledFromHeld: boolean;
  availableCentres: RoleCentreRef[];
}) {
  const { next, current } = args;
  if (!next || next.is_national || next.owner_centre_id) return null;
  const all = args.canGiveAll && current.all;
  if (!all && current.ids.length === 0) {
    return args.prefilledFromHeld ? { allCentres: true, unticked: [] } : null;
  }
  const unticked = all
    ? []
    : args.availableCentres
        .map((item) => item.id)
        .filter((centreId) => !current.ids.includes(centreId));
  return { allCentres: all, unticked };
}

export function useRoleCentresEditor(args: EditorInputs) {
  const { assignments, assignableRoles, centres, assignableCentreIds, now } =
    args;
  const canGiveAll = useCanGiveAll();
  const [roleId, setRoleId] = React.useState("");
  const [allCentres, setAllCentres] = React.useState(true);
  const [unticked, setUnticked] = React.useState<string[]>([]);
  const selectedRole = assignableRoles.find((item) => item.id === roleId);
  const availableCentres = React.useMemo(
    () => centres.filter((item) => assignableCentreIds.includes(item.id)),
    [assignableCentreIds, centres],
  );
  const derived = withLabel(
    deriveCentres({
      selectedRole,
      roleId,
      availableCentres,
      canGiveAll,
      allCentres,
      unticked,
      assignments,
      now,
    }),
  );

  function chooseRole(id: string) {
    const prefilledFromHeld =
      derived.editMode && (derived.heldAll || derived.held.ids.length > 0);
    setRoleId(id);
    const ticks = ticksForRole({
      next: assignableRoles.find((item) => item.id === id),
      current: heldCentres(assignments, id, now),
      canGiveAll,
      prefilledFromHeld,
      availableCentres,
    });
    if (!ticks) return;
    setAllCentres(ticks.allCentres);
    setUnticked(ticks.unticked);
  }

  const toggleCentre = (id: string) =>
    setUnticked((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );

  return {
    ...derived,
    roleId,
    selectedRole,
    chooseRole,
    clearRole: () => setRoleId(""),
    allCentres,
    setAllCentres,
    toggleCentre,
    availableCentres,
    canGiveAll,
  };
}
