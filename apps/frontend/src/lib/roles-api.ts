"use client";

/**
 * Roles admin data layer — for Settings → Roles & permissions.
 *  - GET    /users                            -> [{id, name}] (picker)
 *  - GET    /users/{id}/roles                 -> UserRoleAssignment[]
 *  - POST   /users/{id}/roles                 -> assign a role
 *  - DELETE /users/{id}/roles/{assignmentId}  -> revoke a role
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  RoleAssignmentCreate,
  UserRef,
  UserRoleAssignment,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type { UserRef } from "@/lib/api-types";

/** The five SIMS roles. `national` roles ignore centre scope. */
export const ASSIGNABLE_ROLES = [
  { name: "NATIONAL_ADMIN", label: "National admin", national: true },
  { name: "NATIONAL_VIEWER", label: "National viewer", national: true },
  { name: "CENTRE_ADMIN", label: "Centre admin", national: false },
  { name: "COORDINATOR", label: "Coordinator", national: false },
  { name: "VIEWER", label: "Viewer", national: false },
] as const;

export function roleLabel(name: string): string {
  return ASSIGNABLE_ROLES.find((r) => r.name === name)?.label ?? name;
}

/** All active users as {id, name}. */
export function useUsers() {
  return useQuery({
    queryKey: queryKeys.users,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<UserRef[]>("/api/v1/users");
      return data;
    },
  });
}

/** A user's current role assignments (enriched with role + centre names). */
export function useUserRoles(userId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.userRoles(userId),
    enabled: !!userId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<UserRoleAssignment[]>(
        `/api/v1/users/${userId}/roles`,
      );
      return data;
    },
  });
}

export function useAssignRole(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: RoleAssignmentCreate) => {
      return withTotpStepUp(async () => {
        const { data } = await api.post<UserRoleAssignment>(
          `/api/v1/users/${userId}/roles`,
          body,
        );
        return data;
      });
    },
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: queryKeys.userRoles(userId) }),
  });
}

export function useRevokeRole(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (assignmentId: string) => {
      return withTotpStepUp(async () => {
        await api.delete(`/api/v1/users/${userId}/roles/${assignmentId}`);
        return assignmentId;
      });
    },
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: queryKeys.userRoles(userId) }),
  });
}
