"use client";

/**
 * Current-user hook — fetches GET /users/me once on app load and caches it
 * (React Query), exposing the signed-in user's roles, effective permissions and
 * centre scope. This is the single source of truth the UI uses to decide what to
 * show; the backend independently enforces the same permissions on every route.
 */
import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";

export interface CurrentUser {
  id: string;
  username: string;
  email: string | null;
  first_name: string | null;
  last_name: string | null;
  is_active: boolean;
  roles: string[];
  permissions: string[];
  centre_ids: string[];
  is_national: boolean;
}

async function fetchMe(): Promise<CurrentUser> {
  const { data } = await api.get<CurrentUser>("/api/v1/users/me");
  return data;
}

// Highest-to-lowest precedence, for the "your role" display label.
const ROLE_RANK = [
  "NATIONAL_ADMIN",
  "NATIONAL_VIEWER",
  "CENTRE_ADMIN",
  "COORDINATOR",
  "VIEWER",
];

const ROLE_LABELS: Record<string, string> = {
  NATIONAL_ADMIN: "National admin",
  NATIONAL_VIEWER: "National viewer",
  CENTRE_ADMIN: "Centre admin",
  COORDINATOR: "Coordinator",
  VIEWER: "Viewer",
  DEV_SUPERUSER: "Developer",
};

export function useCurrentUser() {
  const query = useQuery({
    queryKey: ["current-user"],
    queryFn: fetchMe,
    staleTime: 5 * 60 * 1000,
    retry: 1,
  });

  const me = query.data ?? null;
  const permissionSet = React.useMemo(
    () => new Set(me?.permissions ?? []),
    [me],
  );

  const can = React.useCallback(
    (perm: string | string[]) => {
      const perms = Array.isArray(perm) ? perm : [perm];
      return perms.some((p) => permissionSet.has(p));
    },
    [permissionSet],
  );

  const hasRole = React.useCallback(
    (role: string | string[]) => {
      const roles = Array.isArray(role) ? role : [role];
      return roles.some((r) => (me?.roles ?? []).includes(r));
    },
    [me],
  );

  const highestRole = React.useMemo(() => {
    const roles = me?.roles ?? [];
    if (roles.includes("DEV_SUPERUSER")) return "DEV_SUPERUSER";
    return ROLE_RANK.find((r) => roles.includes(r)) ?? null;
  }, [me]);

  return {
    user: me,
    roles: me?.roles ?? [],
    permissions: me?.permissions ?? [],
    centreIds: me?.centre_ids ?? [],
    isNational: me?.is_national ?? false,
    can,
    hasRole,
    highestRole,
    highestRoleLabel: highestRole
      ? (ROLE_LABELS[highestRole] ?? highestRole)
      : null,
    fullName:
      [me?.first_name, me?.last_name].filter(Boolean).join(" ").trim() ||
      me?.username ||
      me?.email ||
      "",
    /** True when the user has no effective permissions (pending role assignment). */
    hasNoAccess: !!me && me.permissions.length === 0,
    isLoading: query.isLoading,
    isError: query.isError,
  };
}
