"use client";

import * as React from "react";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

/**
 * The attendance import works on one centre: the database centre. Until the
 * user is loaded, or when no database centre is set, every check is false.
 */
export function useImportCan() {
  const { user, canInCentre } = useCurrentUser();
  const centreId = user?.database_centre_id ?? null;
  return React.useCallback(
    (permission: string | string[]) =>
      centreId !== null && canInCentre(permission, centreId),
    [canInCentre, centreId],
  );
}
