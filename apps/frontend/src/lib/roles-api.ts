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

export interface UserRef {
  id: string;
  name: string;
}

export interface UserRoleAssignment {
  id: string;
  role_id: string;
  role_name: string;
  is_national: boolean;
  centre_id: string | null;
  centre_name: string | null;
  granted_at: string;
  granted_by: string | null;
  valid_from: string;
  expires_at: string | null;
  revoked_at: string | null;
  grant_source: string;
}

export interface RoleAssignmentCreate {
  role_name: string;
  centre_id?: string | null;
  valid_from?: string | null;
  expires_at?: string | null;
  grant_source?: string;
}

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
    queryKey: ["users"],
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      const { data } = await api.get<UserRef[]>("/api/v1/users");
      return data;
    },
  });
}

/** A user's current role assignments (enriched with role + centre names). */
export function useUserRoles(userId: string | undefined) {
  return useQuery({
    queryKey: ["user-roles", userId],
    enabled: !!userId,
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
      const { data } = await api.post<UserRoleAssignment>(
        `/api/v1/users/${userId}/roles`,
        body,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["user-roles", userId] }),
  });
}

export function useRevokeRole(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (assignmentId: string) => {
      await api.delete(`/api/v1/users/${userId}/roles/${assignmentId}`);
      return assignmentId;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["user-roles", userId] }),
  });
}
