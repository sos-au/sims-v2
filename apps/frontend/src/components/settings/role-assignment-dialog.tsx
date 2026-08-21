"use client";

import * as React from "react";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useAssignRole, useRevokeRole, useUserRoles } from "@/lib/roles-api";
import {
  formatDisplayDate,
  getTodayIsoDate,
  toUtcNaiveDateTime,
} from "@/lib/utils";
import type { Centre, RoleCatalogueItem, UserRef } from "@/lib/api-types";

interface RoleAssignmentDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  user: UserRef;
  roles: RoleCatalogueItem[];
  centres: Centre[];
  isNationalUser: boolean;
  centreIds: string[];
}

function errorMessage(error: unknown, fallback: string) {
  const detail = (error as { response?: { data?: { detail?: string } } })
    ?.response?.data?.detail;
  return detail || fallback;
}

export function RoleAssignmentDialog({
  open,
  onOpenChange,
  user,
  roles,
  centres,
  isNationalUser,
  centreIds,
}: RoleAssignmentDialogProps) {
  const { centre: currentCentre } = useCentre();
  const { data: assignments, isLoading } = useUserRoles(
    open ? user.id : undefined,
  );
  const assign = useAssignRole(user.id);
  const revoke = useRevokeRole(user.id);
  const [roleId, setRoleId] = React.useState("");
  const [centreId, setCentreId] = React.useState(currentCentre?.id ?? "");
  const [expiresAt, setExpiresAt] = React.useState("");
  const selectedRole = roles.find((item) => item.id === roleId);
  const roleLabelFor = (name: string) =>
    roles.find((item) => item.name === name)?.label ??
    name.replaceAll("_", " ");
  const availableCentres = React.useMemo(
    () =>
      isNationalUser
        ? centres
        : centres.filter((item) => centreIds.includes(item.id)),
    [centres, centreIds, isNationalUser],
  );
  const needsCentre = selectedRole ? !selectedRole.is_national : false;
  const selectedCentre = availableCentres.find((item) => item.id === centreId);
  const canSubmit =
    !!selectedRole && (!needsCentre || !!centreId) && !assign.isPending;
  const minimumExpiry = getTodayIsoDate(
    needsCentre ? selectedCentre?.timezone : "UTC",
  );

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canSubmit || !selectedRole) return;
    if (expiresAt && expiresAt < minimumExpiry) {
      toast.error("Expiry date cannot be in the past.");
      return;
    }
    assign.mutate(
      {
        role_id: selectedRole.id,
        role_version: selectedRole.version,
        grant_source: "ADMIN",
        centre_id: needsCentre ? centreId : null,
        expires_at: expiresAt
          ? toUtcNaiveDateTime(
              expiresAt,
              needsCentre ? selectedCentre?.timezone : "UTC",
            )
          : null,
      },
      {
        onSuccess: () => {
          toast.success(`${selectedRole.label} assigned to ${user.name}`);
          setRoleId("");
          setExpiresAt("");
        },
        onError: (error: unknown) =>
          toast.error(errorMessage(error, "Could not assign this role")),
      },
    );
  }

  function revokeAssignment(assignmentId: string, label: string) {
    revoke.mutate(assignmentId, {
      onSuccess: () => toast.success(`${label} revoked`),
      onError: (error: unknown) =>
        toast.error(errorMessage(error, "Could not revoke this role")),
    });
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(value) => !assign.isPending && onOpenChange(value)}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Access for {user.name}</DialogTitle>
          <DialogDescription>
            Assign a complete role. Direct user permissions are not used, so
            access stays easy to review.
          </DialogDescription>
        </DialogHeader>
        <section className="space-y-3" aria-labelledby="current-access-heading">
          <div className="flex items-center justify-between">
            <h3 id="current-access-heading" className="font-medium">
              Current access
            </h3>
            <Badge variant="secondary">{assignments?.length ?? 0} roles</Badge>
          </div>
          {isLoading && (
            <p className="text-sm text-muted-foreground">Loading access…</p>
          )}
          {!isLoading && assignments?.length === 0 && (
            <p className="rounded-lg border border-dashed border-border px-3 py-4 text-sm text-muted-foreground">
              No active roles. This user cannot access centre records yet.
            </p>
          )}
          <div className="space-y-2">
            {assignments?.map((assignment) => (
              <div
                key={assignment.id}
                className="flex items-center justify-between gap-3 rounded-lg border border-border px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">
                      {roleLabelFor(assignment.role_name)}
                    </span>
                    {assignment.is_national && (
                      <Badge variant="outline">All centres</Badge>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {assignment.is_national
                      ? "National access"
                      : (assignment.centre_name ?? "Centre scope not set")}
                    {assignment.expires_at
                      ? ` · expires ${
                          formatDisplayDate(
                            assignment.expires_at,
                            centres.find(
                              (item) => item.id === assignment.centre_id,
                            )?.timezone ??
                              (assignment.is_national ? "UTC" : undefined),
                          ) ?? "—"
                        }`
                      : " · no expiry"}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={revoke.isPending}
                  onClick={() =>
                    revokeAssignment(
                      assignment.id,
                      roleLabelFor(assignment.role_name),
                    )
                  }
                >
                  <Icon name="x" /> Revoke
                </Button>
              </div>
            ))}
          </div>
        </section>
        <form
          onSubmit={submit}
          className="space-y-4 border-t border-border pt-4"
        >
          <div>
            <h3 className="font-medium">Give another role</h3>
            <p className="text-sm text-muted-foreground">
              The role name and scope will be recorded in activity history.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="assignment-role">Role</Label>
              <select
                id="assignment-role"
                className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3"
                value={roleId}
                onChange={(event) => setRoleId(event.target.value)}
              >
                <option value="">Choose a role</option>
                {roles
                  .filter((item) => item.is_active)
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
              </select>
              {selectedRole && (
                <p className="text-xs text-muted-foreground">
                  {selectedRole.description || "No description provided."}
                </p>
              )}
            </div>
            {needsCentre && (
              <div className="space-y-2">
                <Label htmlFor="assignment-centre">Centre</Label>
                <select
                  id="assignment-centre"
                  className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3"
                  value={centreId}
                  onChange={(event) => setCentreId(event.target.value)}
                >
                  <option value="">Choose a centre</option>
                  {availableCentres.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <div className="space-y-2">
            <Label htmlFor="assignment-expiry">Expiry date (optional)</Label>
            <input
              id="assignment-expiry"
              type="date"
              className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3"
              value={expiresAt}
              min={minimumExpiry}
              onChange={(event) => setExpiresAt(event.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Leave empty for ongoing access. Use an expiry for temporary cover.
            </p>
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Close
            </Button>
            <Button type="submit" disabled={!canSubmit}>
              {assign.isPending ? "Assigning…" : "Assign role"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
