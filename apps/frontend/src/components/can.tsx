"use client";

/**
 * <Can> — conditionally render children based on the current user's permissions
 * or roles. UI gating only; the backend enforces the real checks.
 *
 *   <Can permission="sevadar.write"><AddButton/></Can>
 *   <Can permission={['rotation.write', 'sevadar.write']}>…</Can>   // any-of
 *   <Can role="NATIONAL_ADMIN" fallback={<Locked/>}>…</Can>
 *
 * When both `permission` and `role` are given, both dimensions must pass (and
 * within each dimension, any one entry suffices).
 */
import * as React from "react";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

interface CanProps {
  permission?: string | string[];
  centreId?: string | null;
  role?: string | string[];
  fallback?: React.ReactNode;
  children: React.ReactNode;
}

export function Can({
  permission,
  centreId,
  role,
  fallback = null,
  children,
}: CanProps) {
  const { can, canInCentre, hasRole, isLoading } = useCurrentUser();

  // Avoid flashing protected UI before /me resolves.
  if (isLoading) return <>{fallback}</>;

  const permOk =
    permission === undefined ||
    (centreId !== undefined
      ? canInCentre(permission, centreId)
      : can(permission));
  const roleOk = role === undefined || hasRole(role);

  return permOk && roleOk ? <>{children}</> : <>{fallback}</>;
}
