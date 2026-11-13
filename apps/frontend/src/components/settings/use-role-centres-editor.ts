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

export function useRoleCentresEditor(args: {
  assignments: UserRoleAssignment[] | undefined;
  assignableRoles: RoleCatalogueItem[];
  centres: RoleCentreRef[];
  assignableCentreIds: string[];
  now: number;
}) {
  const { assignments, assignableRoles, centres, assignableCentreIds, now } =
    args;
  const { isNational, user: me } = useCurrentUser();
  const [roleId, setRoleId] = React.useState("");
  const [allCentres, setAllCentres] = React.useState(true);
  const [unticked, setUnticked] = React.useState<string[]>([]);
  const selectedRole = assignableRoles.find((item) => item.id === roleId);
  const availableCentres = React.useMemo(
    () => centres.filter((item) => assignableCentreIds.includes(item.id)),
    [assignableCentreIds, centres],
  );
  const ownerCentreId = selectedRole?.owner_centre_id ?? null;
  const ownerCentre = availableCentres.find(
    (item) => item.id === ownerCentreId,
  );
  const needsCentre = selectedRole ? !selectedRole.is_national : false;
  const canGiveAll =
    isNational && (me?.national_permissions ?? []).includes("role.assign");
  const editMode = needsCentre && !ownerCentreId;
  const held = heldCentres(assignments, roleId, now);
  const allCentresChosen =
    needsCentre && !ownerCentreId && canGiveAll && allCentres;
  const centreIds = chosenCentreIds({
    needsCentre,
    ownerCentreId,
    allCentresChosen,
    availableCentres,
    unticked,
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

  function chooseRole(id: string) {
    const prefilledFromHeld = editMode && (heldAll || held.ids.length > 0);
    setRoleId(id);
    const next = assignableRoles.find((item) => item.id === id);
    if (!next || next.is_national || next.owner_centre_id) return;
    const current = heldCentres(assignments, id, now);
    const all = canGiveAll && current.all;
    if (!all && current.ids.length === 0) {
      if (prefilledFromHeld) {
        setAllCentres(true);
        setUnticked([]);
      }
      return;
    }
    setAllCentres(all);
    setUnticked(
      all
        ? []
        : availableCentres
            .map((item) => item.id)
            .filter((centreId) => !current.ids.includes(centreId)),
    );
  }

  const toggleCentre = (id: string) =>
    setUnticked((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );

  return {
    roleId,
    selectedRole,
    chooseRole,
    clearRole: () => setRoleId(""),
    allCentres,
    setAllCentres,
    toggleCentre,
    availableCentres,
    ownerCentreId,
    ownerCentre,
    needsCentre,
    canGiveAll,
    held,
    heldAll,
    allCentresChosen,
    centreIds,
    centreOk,
    diff,
    noChange: diff !== null && !diff.changed,
    buttonLabel: submitLabel({
      needsCentre,
      ownerCentreId,
      allCentresChosen,
      count: centreIds.length,
      diff,
      heldAll,
    }),
  };
}
