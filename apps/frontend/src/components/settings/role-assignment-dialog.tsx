"use client";

import * as React from "react";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Icon } from "@/components/icon";
import { useDisplayTimeZone } from "@/components/centre-context";
import {
  useSetRoleCentres,
  useRevokeRole,
  useUserRoles,
} from "@/lib/roles-api";
import { CentrePicker } from "./centre-picker";
import { centreMark, savedMessage, type CentreMark } from "./role-centres";
import { useRoleCentresEditor } from "./use-role-centres-editor";
import {
  formatDisplayDate,
  getTodayIsoDate,
  toUtcNaiveDateTime,
} from "@/lib/utils";
import type {
  RoleCentreRef,
  RoleCatalogueItem,
  UserRef,
} from "@/lib/api-types";

interface RoleAssignmentDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  user: UserRef;
  roles: RoleCatalogueItem[];
  assignableRoles: RoleCatalogueItem[];
  centres: RoleCentreRef[];
  assignableCentreIds: string[];
  tourHostCentreIds?: string[];
  isCurrentUser?: boolean;
}

function errorMessage(error: unknown, fallback: string) {
  return normalizeApiError(error, {
    title: "Request failed",
    description: fallback,
  }).description;
}

function addIsoDays(value: string, days: number) {
  const date = new Date(`${value}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function maximumExpiryDate(value: string, timeZone?: string) {
  const startUtc = toUtcNaiveDateTime(value, timeZone, false);
  if (!startUtc) return addIsoDays(value, 89);
  const latestUtc = Date.parse(`${startUtc}Z`) + 90 * 24 * 60 * 60 * 1000;
  let candidate = addIsoDays(value, 89);
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const candidateUtc = toUtcNaiveDateTime(candidate, timeZone, true);
    if (candidateUtc && Date.parse(`${candidateUtc}Z`) <= latestUtc) {
      return candidate;
    }
    candidate = addIsoDays(candidate, -1);
  }
  return candidate;
}

export function RoleAssignmentDialog({
  open,
  onOpenChange,
  user,
  roles,
  assignableRoles,
  centres,
  assignableCentreIds,
  tourHostCentreIds,
  isCurrentUser = false,
}: RoleAssignmentDialogProps) {
  const {
    data: assignments,
    isLoading,
    isError,
    error,
    refetch,
  } = useUserRoles(open ? user.id : undefined);
  const assignmentTimeZone = useDisplayTimeZone();
  const assign = useSetRoleCentres(user.id);
  const revoke = useRevokeRole(user.id);
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const [validFrom, setValidFrom] = React.useState("");
  const [expiresAt, setExpiresAt] = React.useState("");
  const [reason, setReason] = React.useState("");
  const [showErrors, setShowErrors] = React.useState(false);
  const isScheduled = (validFrom: string) =>
    new Date(validFrom).getTime() > now + 1000;
  const isExpired = (expiresAt: string | null | undefined) =>
    expiresAt != null && new Date(expiresAt).getTime() <= now;
  const visibleAssignments =
    assignments?.filter((assignment) => !isExpired(assignment.expires_at)) ??
    [];
  const scheduledCount = visibleAssignments.filter((assignment) =>
    isScheduled(assignment.valid_from),
  ).length;
  const currentCount = visibleAssignments.length - scheduledCount;
  const roleLabelFor = (name: string) =>
    roles.find((item) => item.name === name)?.label ??
    name.replaceAll("_", " ");
  const editor = useRoleCentresEditor({
    assignments,
    assignableRoles,
    centres,
    assignableCentreIds,
    tourHostCentreIds,
    now,
  });
  const { selectedRole, centreIds, allCentresChosen, noChange } = editor;
  const canSubmit =
    !!selectedRole &&
    editor.centreOk &&
    !editor.missingHeldHost &&
    reason.trim().length >= 5 &&
    !isCurrentUser &&
    !isLoading &&
    !isError &&
    !noChange &&
    !assign.isPending;
  const minimumStart = getTodayIsoDate(assignmentTimeZone);
  const minimumExpiry = validFrom || minimumStart;
  const maximumExpiry = maximumExpiryDate(minimumExpiry, assignmentTimeZone);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setShowErrors(true);
    if (!canSubmit || !selectedRole) return;
    if (validFrom && validFrom < minimumStart) {
      feedback.error("Start date cannot be in the past.");
      return;
    }
    if (expiresAt && expiresAt < minimumExpiry) {
      feedback.error("Expiry date must be on or after the start date.");
      return;
    }
    assign.mutate(
      {
        roleId: selectedRole.id,
        role_version: selectedRole.version,
        all_centres: allCentresChosen,
        centre_ids: centreIds,
        valid_from:
          validFrom && validFrom !== minimumStart
            ? toUtcNaiveDateTime(validFrom, assignmentTimeZone, false)
            : null,
        expires_at: expiresAt
          ? toUtcNaiveDateTime(expiresAt, assignmentTimeZone)
          : null,
        reason: reason.trim(),
      },
      {
        onSuccess: (result) => {
          feedback.success(savedMessage(selectedRole.label, user.name, result));
          editor.clearRole();
          setValidFrom("");
          setExpiresAt("");
          setReason("");
          setShowErrors(false);
        },
        onError: (error: unknown) =>
          feedback.error(errorMessage(error, "Could not assign this role")),
      },
    );
  }

  function revokeAssignment(assignmentId: string, label: string) {
    if (reason.trim().length < 5) {
      feedback.error("Enter reason for this access change first.");
      return;
    }
    revoke.mutate(
      { assignmentId, reason: reason.trim() },
      {
        onSuccess: () => feedback.success(`${label} revoked`),
        onError: (error: unknown) =>
          feedback.error(errorMessage(error, "Could not revoke this role")),
      },
    );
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
            <Badge variant="secondary">
              {currentCount} current
              {scheduledCount > 0 ? ` · ${scheduledCount} scheduled` : ""}
            </Badge>
          </div>
          {isCurrentUser && (
            <p className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
              This is your account. Ask another administrator to remove your
              access.
            </p>
          )}
          {isLoading && (
            <p className="text-sm text-muted-foreground">Loading access…</p>
          )}
          {isError && (
            <div
              className="flex items-center justify-between gap-3 rounded-lg border border-destructive/40 px-3 py-3 text-sm text-destructive"
              role="alert"
            >
              <span>
                {errorMessage(error, "Could not load current access.")}
              </span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => refetch()}
              >
                Try again
              </Button>
            </div>
          )}
          {!isLoading && visibleAssignments.length === 0 && (
            <p className="rounded-lg border border-dashed border-border px-3 py-4 text-sm text-muted-foreground">
              No active roles. This user cannot access centre records yet.
            </p>
          )}
          <div className="space-y-2">
            {visibleAssignments.map((assignment) => (
              <div
                key={assignment.id}
                className="flex items-center justify-between gap-3 rounded-lg border border-border px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">
                      {roleLabelFor(assignment.role_name)}
                    </span>
                    {(assignment.is_national || assignment.all_centres) && (
                      <Badge variant="outline">All centres</Badge>
                    )}
                    {isScheduled(assignment.valid_from) && (
                      <Badge variant="outline">Scheduled</Badge>
                    )}
                  </div>
                  <p className="text-[13px] text-muted-foreground">
                    {assignment.is_national
                      ? "National access"
                      : assignment.all_centres
                        ? "Every active centre"
                        : (assignment.centre_name ?? "Centre scope not set")}
                    {assignment.expires_at
                      ? ` · expires ${
                          formatDisplayDate(assignment.expires_at) ?? "—"
                        }`
                      : " · no expiry"}
                    {assignment.valid_from
                      ? ` · starts ${
                          formatDisplayDate(assignment.valid_from) ?? "—"
                        }`
                      : ""}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Revoke ${roleLabelFor(assignment.role_name)} in ${assignment.centre_name ?? (assignment.is_national ? "all centres" : "unknown centre")}`}
                  disabled={revoke.isPending || isCurrentUser}
                  onClick={() =>
                    revokeAssignment(
                      assignment.id,
                      roleLabelFor(assignment.role_name),
                    )
                  }
                >
                  <Icon name="x" />{" "}
                  {isCurrentUser ? "Ask another admin" : "Revoke"}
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
                disabled={isLoading}
                className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3 disabled:cursor-not-allowed disabled:opacity-50"
                value={editor.roleId}
                onChange={(event) => editor.chooseRole(event.target.value)}

                required
                aria-invalid={showErrors && !selectedRole}
              >
                <option value="">Choose a role</option>
                {assignableRoles.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
              {showErrors && !selectedRole && (
                <p className="text-xs text-destructive" role="alert">
                  Choose a role.
                </p>
              )}
              {selectedRole && (
                <p className="text-[13px] text-muted-foreground">
                  {selectedRole.description || "No description provided."}
                </p>
              )}
            </div>
          </div>
          {editor.needsCentre && (
            <EditorCentreSection editor={editor} centres={centres} />
          )}
          {editor.missingHeldHost && (
            <p role="alert" className="text-sm text-destructive">
              An existing tour host is not in this list. Clear the centre search
              or ask an administrator who can see all assigned hosts.
            </p>
          )}
          <div className="space-y-2">
            <Label htmlFor="assignment-start">Start date (optional)</Label>
            <Input
              id="assignment-start"
              type="date"
              value={validFrom}
              min={minimumStart}
              onChange={(event) => setValidFrom(event.target.value)}
            />
            <p className="text-[13px] text-muted-foreground">
              Use a future date for scheduled access. Time uses the time zone of
              the database centre.
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="assignment-expiry">Expiry date (optional)</Label>
            <Input
              id="assignment-expiry"
              type="date"
              value={expiresAt}
              min={minimumExpiry}
              max={maximumExpiry}
              onChange={(event) => setExpiresAt(event.target.value)}
            />
            <p className="text-[13px] text-muted-foreground">
              Leave empty for ongoing access. Use an expiry for temporary cover.
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="assignment-reason">Reason for access change</Label>
            <Textarea
              id="assignment-reason"
              className="min-h-20"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Explain why access is being assigned or revoked."
              minLength={5}
              maxLength={500}
              required
              aria-invalid={showErrors && reason.trim().length < 5}
            />
            {showErrors && reason.trim().length < 5 && (
              <p className="text-xs text-destructive" role="alert">
                Explain why access is needed with at least 5 characters.
              </p>
            )}
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Close
            </Button>
            <Button
              type="submit"
              disabled={
                isCurrentUser ||
                assign.isPending ||
                isLoading ||
                isError ||
                noChange ||
                !editor.centreOk ||
                editor.missingHeldHost
              }
            >
              {assign.isPending ? "Assigning…" : editor.buttonLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

type Editor = ReturnType<typeof useRoleCentresEditor>;

function EditorCentreSection({
  editor,
  centres,
}: {
  editor: Editor;
  centres: RoleCentreRef[];
}) {
  const { diff, held, heldAll, centreIds, allCentresChosen } = editor;
  return (
    <CentreSection
      ownerCentre={editor.ownerCentre}
      ownerCentreMissing={!!editor.ownerCentreId && !editor.ownerCentre}
      ownerCentreName={
        centres.find((item) => item.id === editor.ownerCentreId)?.name
      }
      centres={editor.availableCentres}
      selectedIds={centreIds}
      canGiveAll={editor.canGiveAll}
      allCentres={editor.allCentres}
      onAllCentresChange={editor.setAllCentres}
      markFor={
        diff?.hasHeld
          ? (id) =>
              centreMark(
                diff,
                { all: heldAll, ids: held.ids },
                centreIds.includes(id) || allCentresChosen,
                id,
              )
          : undefined
      }
      onToggle={editor.toggleCentre}
    />
  );
}

interface CentreSectionProps {
  ownerCentre: RoleCentreRef | undefined;
  ownerCentreMissing: boolean;
  ownerCentreName: string | undefined;
  centres: RoleCentreRef[];
  selectedIds: string[];
  canGiveAll: boolean;
  allCentres: boolean;
  onAllCentresChange: (value: boolean) => void;
  onToggle: (id: string) => void;
  markFor?: (id: string) => CentreMark | undefined;
}

function CentreSection(props: CentreSectionProps) {
  if (props.ownerCentre) {
    const name = props.ownerCentre.name;
    return (
      <p className="text-sm text-muted-foreground">
        This role belongs to {name}, so it can only be given at {name}.
      </p>
    );
  }
  if (props.ownerCentreMissing) {
    const centreName = props.ownerCentreName ?? "its centre";
    return (
      <p className="text-sm text-destructive" role="alert">
        You cannot give this role, because it belongs to {centreName} and you do
        not manage {centreName}. Ask a {centreName} administrator to give it.
      </p>
    );
  }
  return (
    <CentrePicker
      centres={props.centres}
      selectedIds={props.selectedIds}
      onToggle={props.onToggle}
      allCentres={props.allCentres}
      onAllCentresChange={
        props.canGiveAll ? props.onAllCentresChange : undefined
      }
      markFor={props.markFor}
    />
  );
}
