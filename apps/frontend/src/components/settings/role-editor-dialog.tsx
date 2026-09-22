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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Icon } from "@/components/icon";
import { useCloneRole, useCreateRole, useUpdateRole } from "@/lib/roles-api";
import type {
  PermissionCatalogueItem,
  RoleCentreRef,
  RoleCatalogueItem,
} from "@/lib/api-types";

type EditorMode = "create" | "edit" | "clone";

const NATIONAL_ONLY_PERMISSIONS = new Set(["seva_area.manage"]);

interface RoleEditorDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: EditorMode;
  role?: RoleCatalogueItem;
  permissions: PermissionCatalogueItem[];
  centres: RoleCentreRef[];
  manageableCentreIds: string[];
  nationalPermissionCodes: string[];
  permissionsByCentre: Record<string, string[]>;
}

function errorMessage(error: unknown, fallback: string) {
  return normalizeApiError(error, {
    title: "Request failed",
    description: fallback,
  }).description;
}

function permissionGroups(permissions: PermissionCatalogueItem[]) {
  const groups = new Map<string, PermissionCatalogueItem[]>();
  for (const permission of permissions) {
    const group = groups.get(permission.module) ?? [];
    group.push(permission);
    groups.set(permission.module, group);
  }
  return [...groups.entries()];
}

function moduleLabel(module: string) {
  return module
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function RoleEditorDialog({
  open,
  onOpenChange,
  mode,
  role,
  permissions,
  centres,
  manageableCentreIds,
  nationalPermissionCodes,
  permissionsByCentre,
}: RoleEditorDialogProps) {
  const availableCentres = React.useMemo(
    () => centres.filter((item) => manageableCentreIds.includes(item.id)),
    [centres, manageableCentreIds],
  );
  const create = useCreateRole();
  const update = useUpdateRole(role?.id ?? "");
  const clone = useCloneRole(role?.id ?? "");
  const [label, setLabel] = React.useState(
    mode === "create" ? "" : (role?.label ?? ""),
  );
  const [description, setDescription] = React.useState(
    mode === "create" ? "" : (role?.description ?? ""),
  );
  const [reason, setReason] = React.useState("");
  const [showErrors, setShowErrors] = React.useState(false);
  const [scope, setScope] = React.useState(
    role?.is_national ? "national" : "centre",
  );
  const [ownerCentreId, setOwnerCentreId] = React.useState(
    role?.owner_centre_id ?? availableCentres[0]?.id ?? "",
  );
  const [selectedCodes, setSelectedCodes] = React.useState<string[]>(
    role?.permission_codes ?? [],
  );
  const [roleVersion] = React.useState(() => role?.version ?? null);
  const isNational =
    mode === "edit" || mode === "clone"
      ? (role?.is_national ?? false)
      : scope === "national";
  const effectiveOwner = isNational ? null : ownerCentreId || null;
  const isExistingUnavailableOwner =
    mode === "edit" && role?.owner_centre_id === effectiveOwner;
  const allowedPermissionCodes = new Set(
    isNational
      ? nationalPermissionCodes
      : [
          ...nationalPermissionCodes,
          ...(effectiveOwner
            ? (permissionsByCentre[effectiveOwner] ?? [])
            : []),
          ...(isExistingUnavailableOwner ? selectedCodes : []),
        ],
  );
  if (!isNational) {
    for (const code of NATIONAL_ONLY_PERMISSIONS) {
      allowedPermissionCodes.delete(code);
    }
  }
  const visiblePermissions = permissions.filter((permission) =>
    allowedPermissionCodes.has(permission.code),
  );
  const unavailableSelectedCodes = selectedCodes.filter(
    (code) => !allowedPermissionCodes.has(code),
  );
  const ownerIsAvailable =
    isNational ||
    isExistingUnavailableOwner ||
    availableCentres.some((item) => item.id === effectiveOwner);
  const isPending = create.isPending || update.isPending || clone.isPending;
  const canSubmit =
    label.trim().length >= 2 &&
    description.trim().length >= 5 &&
    reason.trim().length >= 5 &&
    selectedCodes.length > 0 &&
    (isNational || (!!effectiveOwner && ownerIsAvailable)) &&
    unavailableSelectedCodes.length === 0 &&
    !isPending;

  function togglePermission(code: string) {
    setSelectedCodes((current) =>
      current.includes(code)
        ? current.filter((item) => item !== code)
        : [...current, code],
    );
  }

  function close() {
    if (!isPending) onOpenChange(false);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setShowErrors(true);
    if (!canSubmit) return;
    const common = {
      label: label.trim(),
      description: description.trim(),
      permission_codes: selectedCodes,
      reason: reason.trim(),
    };
    const callbacks = {
      onSuccess: () => {
        feedback.success(
          mode === "edit"
            ? "Role updated"
            : mode === "clone"
              ? "Role cloned"
              : "Role created",
        );
        onOpenChange(false);
      },
      onError: (error: unknown) =>
        feedback.error(errorMessage(error, "Could not save this role")),
    };
    if (mode === "create") {
      create.mutate(
        {
          ...common,
          is_national: isNational,
          owner_centre_id: effectiveOwner,
        },
        callbacks,
      );
      return;
    }
    if (mode === "edit" && role) {
      update.mutate(
        { ...common, version: roleVersion ?? role.version },
        callbacks,
      );
      return;
    }
    if (role) {
      clone.mutate({ ...common, owner_centre_id: effectiveOwner }, callbacks);
    }
  }

  const title =
    mode === "edit"
      ? `Edit ${role?.label ?? "role"}`
      : mode === "clone"
        ? `Clone ${role?.label ?? "role"}`
        : "Create custom role";
  const groups = permissionGroups(visiblePermissions);

  return (
    <Dialog
      open={open}
      onOpenChange={(value) => !isPending && onOpenChange(value)}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            Choose only access this role needs. Users receive these permissions
            in the selected scope.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-5">
          {showErrors && !canSubmit && (
            <p className="text-sm text-destructive" role="alert">
              Complete required fields before saving this role.
            </p>
          )}
          {mode !== "edit" && role && (
            <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm">
              <Icon name="copy" className="size-4 text-muted-foreground" />
              Based on <strong>{role.label}</strong>. You can change its name
              and permissions without changing source role.
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="role-label">Role name</Label>
              <Input
                id="role-label"
                value={label}
                onChange={(event) => setLabel(event.target.value)}
                placeholder="For example, Event steward"
                maxLength={120}
                minLength={2}
                required
                aria-invalid={showErrors && label.trim().length < 2}
                autoFocus
              />
              {showErrors && label.trim().length < 2 && (
                <p className="text-xs text-destructive" role="alert">
                  Enter role name with at least 2 characters.
                </p>
              )}
              <p className="text-xs text-muted-foreground">
                Use words people will recognise. Avoid permission codes.
              </p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="role-scope">Where can this role be used?</Label>
              <select
                id="role-scope"
                className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3 disabled:opacity-50"
                value={scope}
                disabled={mode !== "create" || !!role?.is_national}
                onChange={(event) => {
                  setScope(event.target.value);
                  if (event.target.value === "national") setOwnerCentreId("");
                }}
              >
                {nationalPermissionCodes.includes("role.manage") &&
                  (mode === "create" || role?.is_national) && (
                    <option value="national">All centres</option>
                  )}
                <option value="centre">One centre</option>
              </select>
              {mode === "edit" || (mode === "clone" && role?.is_national) ? (
                <p className="text-xs text-muted-foreground">
                  Scope is fixed. Clone a centre role to choose another centre.
                </p>
              ) : (
                <p className="text-xs text-muted-foreground">
                  A centre role cannot be used at another centre.
                </p>
              )}
            </div>
          </div>
          {!isNational && (mode === "create" || mode === "clone") && (
            <div className="space-y-2">
              <Label htmlFor="role-centre">Owning centre</Label>
              <select
                id="role-centre"
                className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3"
                value={ownerCentreId}
                onChange={(event) => setOwnerCentreId(event.target.value)}
                required
                aria-invalid={showErrors && !ownerIsAvailable}
              >
                <option value="">Choose a centre</option>
                {availableCentres.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
              {showErrors && !ownerIsAvailable && (
                <p className="text-xs text-destructive" role="alert">
                  Choose centre you can manage.
                </p>
              )}
            </div>
          )}
          <div className="space-y-2">
            <Label htmlFor="role-description">What is this role for?</Label>
            <Textarea
              id="role-description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="Describe the work this role supports."
              maxLength={500}
              minLength={5}
              required
              aria-invalid={showErrors && description.trim().length < 5}
              rows={3}
            />
            {showErrors && description.trim().length < 5 && (
              <p className="text-xs text-destructive" role="alert">
                Describe role with at least 5 characters.
              </p>
            )}
          </div>
          <section className="space-y-3" aria-labelledby="permission-heading">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h3 id="permission-heading" className="font-medium">
                  Access this role gives
                </h3>
                <p className="text-xs text-muted-foreground">
                  Select at least one permission. Descriptions use everyday
                  language. Only access within your management scope is shown.
                </p>
              </div>
              <Badge variant="secondary">{selectedCodes.length} selected</Badge>
            </div>
            {unavailableSelectedCodes.length > 0 && (
              <div className="space-y-2" role="alert">
                <p className="text-sm text-destructive">
                  Some selected access is outside your scope. Remove it before
                  saving.
                </p>
                <div className="flex flex-wrap gap-2">
                  {unavailableSelectedCodes.map((code) => (
                    <Button
                      key={code}
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => togglePermission(code)}
                    >
                      Remove {code}
                    </Button>
                  ))}
                </div>
              </div>
            )}
            {showErrors && selectedCodes.length === 0 && (
              <p className="text-sm text-destructive" role="alert">
                Select at least one permission.
              </p>
            )}
            <div className="grid gap-3 sm:grid-cols-2">
              {groups.map(([module, items]) => (
                <fieldset
                  key={module}
                  className="rounded-lg border border-border p-3"
                >
                  <legend className="px-1 text-sm font-medium">
                    {moduleLabel(module)}
                  </legend>
                  <div className="mt-2 space-y-2">
                    {items.map((permission) => (
                      <label
                        key={permission.code}
                        className="flex cursor-pointer items-start gap-2 rounded-md px-1 py-1.5 text-sm hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          checked={selectedCodes.includes(permission.code)}
                          onChange={() => togglePermission(permission.code)}
                          className="mt-0.5 size-4 accent-[var(--action)]"
                        />
                        <span>{permission.description || permission.code}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
            </div>
          </section>
          <div className="space-y-2">
            <Label htmlFor="role-reason">Why are you making this change?</Label>
            <Textarea
              id="role-reason"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="This is saved in the activity history."
              maxLength={500}
              minLength={5}
              required
              aria-invalid={showErrors && reason.trim().length < 5}
              rows={2}
            />
            {showErrors && reason.trim().length < 5 && (
              <p className="text-xs text-destructive" role="alert">
                Explain change with at least 5 characters.
              </p>
            )}
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={close}
              disabled={isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isPending}>
              {isPending
                ? "Saving…"
                : mode === "edit"
                  ? "Save changes"
                  : mode === "clone"
                    ? "Create copy"
                    : "Create role"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
