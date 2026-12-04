"use client";

import * as React from "react";
import Link from "next/link";
import { feedback } from "@/lib/feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { Icon } from "@/components/icon";
import { RoleAssignmentDialog } from "@/components/settings/role-assignment-dialog";
import { RoleEditorDialog } from "@/components/settings/role-editor-dialog";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { auditLogHref } from "@/lib/audit-display";
import {
  useArchiveRole,
  useAllRoleCatalogue,
  useRoleAssignees,
  useRoleCatalogue,
} from "@/lib/roles-api";
import type { RoleCatalogueItem, UserRef } from "@/lib/api-types";

type EditorState = {
  mode: "create" | "edit" | "clone";
  role?: RoleCatalogueItem;
} | null;

const ROLE_ASSIGNEE_PAGE_SIZE = 200;
const ROLE_CATALOGUE_PAGE_SIZE = 200;

function moduleLabel(module: string) {
  return module
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function RoleScope({
  role,
  centres,
}: {
  role: RoleCatalogueItem;
  centres: { id: string; name: string }[];
}) {
  if (role.is_national) {
    return (
      <span className="inline-flex items-center gap-1.5 text-sm">
        <Icon name="globe" className="size-4 text-[var(--action)]" />
        All centres
      </span>
    );
  }
  const owner = centres.find((centre) => centre.id === role.owner_centre_id);
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <Icon name="mapPin" className="size-4 text-muted-foreground" />
      {owner?.name ?? "Centre role"}
    </span>
  );
}

export default function RolesPage() {
  const {
    can,
    canInCentre,
    user: currentUser,
    isLoading: meLoading,
  } = useCurrentUser();
  const [rolePage, setRolePage] = React.useState(0);
  const [centreSearch, setCentreSearch] = React.useState("");
  const deferredCentreSearch = React.useDeferredValue(centreSearch.trim());
  const catalogue = useRoleCatalogue(
    rolePage * ROLE_CATALOGUE_PAGE_SIZE,
    deferredCentreSearch,
  );
  const canAssign = can("role.assign");
  const [userSearch, setUserSearch] = React.useState("");
  const [assigneePage, setAssigneePage] = React.useState(0);
  const deferredUserSearch = React.useDeferredValue(userSearch.trim());
  const {
    data: users,
    isLoading: usersLoading,
    isError: usersError,
    refetch: refetchUsers,
  } = useRoleAssignees(
    canAssign,
    deferredUserSearch,
    assigneePage * ROLE_ASSIGNEE_PAGE_SIZE,
  );
  const [selectedRoleId, setSelectedRoleId] = React.useState<string | null>(
    null,
  );
  const [editor, setEditor] = React.useState<EditorState>(null);
  const [archiveRole, setArchiveRole] =
    React.useState<RoleCatalogueItem | null>(null);
  const [assignmentUser, setAssignmentUser] = React.useState<UserRef | null>(
    null,
  );
  const allRoleCatalogue = useAllRoleCatalogue(canAssign, deferredCentreSearch);

  const roles = catalogue.data?.roles ?? [];
  const assignmentRoles = allRoleCatalogue.data?.roles ?? [];
  const roleTotal = catalogue.data?.total ?? 0;
  const centres = catalogue.data?.centres ?? [];
  const selectedRole =
    roles.find((role) => role.id === selectedRoleId) ?? roles[0];
  const permissions = catalogue.data?.permissions ?? [];
  const archive = useArchiveRole(archiveRole?.id ?? "");
  const canCreateNational = canInCentre("role.manage", null);
  const nationalPermissionCodes = currentUser?.national_permissions ?? [];
  const permissionsByCentre = currentUser?.permissions_by_centre ?? {};
  const manageableCentreIds = centres
    .filter((centre) => canInCentre("role.manage", centre.id))
    .map((centre) => centre.id);
  const canCreateCentre = manageableCentreIds.length > 0;
  const assignableCentreIds = centres
    .filter((centre) => canInCentre("role.assign", centre.id))
    .map((centre) => centre.id);
  const assignableRoles = assignmentRoles.filter((role) => {
    if (!role.is_active) return false;
    if (role.is_national) {
      return (
        canInCentre("role.assign", null) &&
        role.permission_codes.every((code) =>
          nationalPermissionCodes.includes(code),
        )
      );
    }
    const candidateCentreIds = role.owner_centre_id
      ? assignableCentreIds.filter((id) => id === role.owner_centre_id)
      : assignableCentreIds;
    return candidateCentreIds.some((centreId) => {
      const permissionCeiling = new Set([
        ...nationalPermissionCodes,
        ...(permissionsByCentre[centreId] ?? []),
      ]);
      return role.permission_codes.every((code) => permissionCeiling.has(code));
    });
  });
  const rawUsers = users ?? [];
  const displayUsers = rawUsers.slice(0, ROLE_ASSIGNEE_PAGE_SIZE);
  const hasNextAssigneePage =
    rawUsers.length > ROLE_ASSIGNEE_PAGE_SIZE &&
    assigneePage * ROLE_ASSIGNEE_PAGE_SIZE < 100_000;

  if (meLoading) return null;

  if (!can("role.read") && !canAssign && !can("role.manage")) {
    return (
      <Card className="mx-auto mt-10 max-w-lg">
        <CardHeader>
          <CardTitle>You do not have access to role settings</CardTitle>
          <CardDescription>
            Ask a national administrator for access to view or manage roles.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  return (
    <div className="page field-sheet field-sheet-list settings-detail-page fade-in">
      <header className="page-head mb-6">
        <div>
          <h1 className="title">Roles &amp; Permissions</h1>
          <p className="subtitle settings-detail-intro max-w-2xl">
            Decide what people can do. Built-in roles are protected; custom
            roles make centre access easier to review.
          </p>
        </div>
        {can("role.manage") && (canCreateNational || canCreateCentre) && (
          <Button onClick={() => setEditor({ mode: "create" })}>
            <Icon name="plus" /> Create custom role
          </Button>
        )}
      </header>

      {catalogue.isLoading && (
        <Card className="settings-detail-card">
          <CardContent className="py-8 text-sm text-muted-foreground">
            Loading role catalogue…
          </CardContent>
        </Card>
      )}
      {catalogue.isError && (
        <Card className="settings-detail-card">
          <CardContent className="py-8 text-sm text-destructive">
            Role catalogue could not load. Refresh page and try again.
          </CardContent>
        </Card>
      )}

      {!catalogue.isLoading && !catalogue.isError && (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.65fr)]">
          <Card className="settings-detail-card min-w-0">
            <CardHeader className="border-b">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <CardTitle>Role catalogue</CardTitle>
                  <CardDescription>
                    {roleTotal} active roles. Select one to see its access and
                    safeguards.
                  </CardDescription>
                </div>
                <Input
                  aria-label="Search centres"
                  className="sm:max-w-xs"
                  placeholder="Search centres"
                  value={centreSearch}
                  onChange={(event) => {
                    setCentreSearch(event.target.value);
                    setRolePage(0);
                  }}
                />
              </div>
              {catalogue.data?.centres_has_next && (
                <CardDescription className="pt-2 text-amber-700 dark:text-amber-300">
                  More than 500 centres match. Refine centre search to select a
                  centre outside first page.
                </CardDescription>
              )}
            </CardHeader>
            <CardContent className="p-0">
              <Table className="min-w-[640px]">
                <TableHeader>
                  <TableRow>
                    <TableHead>Role</TableHead>
                    <TableHead>Scope</TableHead>
                    <TableHead>Access</TableHead>
                    <TableHead className="text-right">People</TableHead>
                    <TableHead className="w-10">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {roles.map((role) => (
                    <TableRow
                      key={role.id}
                      data-state={
                        selectedRole?.id === role.id ? "selected" : undefined
                      }
                    >
                      <TableCell>
                        <button
                          type="button"
                          aria-pressed={selectedRole?.id === role.id}
                          className="text-left outline-none focus-visible:rounded focus-visible:ring-3 focus-visible:ring-ring/50"
                          onClick={() => setSelectedRoleId(role.id)}
                        >
                          <span className="block font-medium">
                            {role.label}
                          </span>
                          <span className="mt-0.5 block max-w-64 truncate text-[13px] text-muted-foreground">
                            {role.description || "No description"}
                          </span>
                        </button>
                      </TableCell>
                      <TableCell>
                        <RoleScope role={role} centres={centres} />
                      </TableCell>
                      <TableCell>
                        <span className="tabular-nums text-sm">
                          {role.permission_codes.length} permissions
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        <span>{role.assigned_user_count}</span>
                        {role.scheduled_user_count > 0 && (
                          <span className="ml-2 text-[13px] text-muted-foreground">
                            +{role.scheduled_user_count} scheduled
                          </span>
                        )}
                      </TableCell>
                      <TableCell>
                        {role.is_system ? (
                          <Badge variant="outline">Built in</Badge>
                        ) : (
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`Select ${role.label}`}
                            onClick={() => setSelectedRoleId(role.id)}
                          >
                            <Icon name="dots" />
                          </Button>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <div className="flex items-center justify-between border-t border-border px-4 py-3 text-sm text-muted-foreground">
                <span>
                  Page {rolePage + 1} of{" "}
                  {Math.max(1, Math.ceil(roleTotal / ROLE_CATALOGUE_PAGE_SIZE))}
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={rolePage === 0 || catalogue.isLoading}
                    onClick={() =>
                      setRolePage((current) => Math.max(0, current - 1))
                    }
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!catalogue.data?.has_next || catalogue.isLoading}
                    onClick={() => setRolePage((current) => current + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>

          {selectedRole && (
            <div aria-live="polite">
              <RoleDetail
                role={selectedRole}
                permissions={permissions}
                canManage={selectedRole.can_edit}
                canClone={
                  can("role.manage") &&
                  (selectedRole.can_edit ||
                    (selectedRole.is_national
                      ? canCreateNational
                      : selectedRole.owner_centre_id
                        ? canInCentre(
                            "role.manage",
                            selectedRole.owner_centre_id,
                          )
                        : canCreateCentre))
                }
                canCreateNational={canCreateNational}
                centres={centres}
                onEdit={() => setEditor({ mode: "edit", role: selectedRole })}
                onClone={() => setEditor({ mode: "clone", role: selectedRole })}
                onArchive={() => setArchiveRole(selectedRole)}
              />
            </div>
          )}
        </div>
      )}

      {canAssign && (
        <Card className="settings-detail-card mt-6">
          <CardHeader className="border-b sm:flex-row sm:items-end sm:justify-between">
            <div>
              <CardTitle>Assign access to people</CardTitle>
              <CardDescription>
                Give someone a complete role. Provisioning and password changes
                belong in{" "}
                <Link
                  href="/settings/users"
                  className="font-medium text-primary underline-offset-4 hover:underline"
                >
                  User management
                </Link>
                .
              </CardDescription>
            </div>
            <div className="relative w-full sm:w-64">
              <Icon
                name="search"
                className="pointer-events-none absolute top-2 left-2.5 size-4 text-muted-foreground"
              />
              <Input
                aria-label="Find a person"
                value={userSearch}
                onChange={(event) => {
                  setUserSearch(event.target.value);
                  setAssigneePage(0);
                }}
                placeholder="Find a person"
                className="pl-8"
              />
            </div>
          </CardHeader>
          {allRoleCatalogue.isError && (
            <CardContent className="border-b py-3 text-sm text-destructive">
              <div className="flex items-center justify-between gap-3">
                <span>Complete role catalogue could not load.</span>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => allRoleCatalogue.refetch()}
                >
                  Try again
                </Button>
              </div>
            </CardContent>
          )}
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>User</TableHead>
                  <TableHead>Roles</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {usersLoading && (
                  <TableRow>
                    <TableCell
                      colSpan={3}
                      className="py-6 text-muted-foreground"
                    >
                      Loading people…
                    </TableCell>
                  </TableRow>
                )}
                {usersError && (
                  <TableRow>
                    <TableCell
                      colSpan={3}
                      className="py-6 text-destructive"
                      role="alert"
                    >
                      <div className="flex items-center justify-center gap-3">
                        <span>Could not load people.</span>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => refetchUsers()}
                        >
                          Try again
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                )}
                {!usersLoading &&
                  !usersError &&
                  displayUsers.map((user) => (
                    <TableRow key={user.id}>
                      <TableCell className="font-medium">{user.name}</TableCell>
                      <TableCell>
                        <div className="flex flex-wrap gap-1">
                          {(user.role_labels ?? []).length === 0 ? (
                            <span className="text-sm text-muted-foreground">
                              —
                            </span>
                          ) : (
                            (user.role_labels ?? []).map((label) => (
                              <Badge
                                key={label}
                                variant="secondary"
                                className="text-xs"
                              >
                                {label}
                              </Badge>
                            ))
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex justify-end gap-2">
                          {can("audit.read") && (
                            <Link
                              className="inline-flex h-9 items-center gap-2 rounded-md border border-border px-3 text-sm font-medium hover:bg-muted"
                              href={auditLogHref("user", user.username)}
                              aria-label={`View history for ${user.name}`}
                            >
                              <Icon name="history" /> History
                            </Link>
                          )}
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={
                              user.id === currentUser?.id ||
                              allRoleCatalogue.isLoading ||
                              allRoleCatalogue.isError
                            }
                            onClick={() => setAssignmentUser(user)}
                          >
                            <Icon name="assign" />
                            {user.id === currentUser?.id
                              ? "Your account"
                              : "Manage access"}
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                {!usersLoading && !usersError && displayUsers.length === 0 && (
                  <TableRow>
                    <TableCell
                      colSpan={3}
                      className="py-6 text-muted-foreground"
                    >
                      No matching people.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
            <div className="flex items-center justify-between border-t border-border px-4 py-3 text-sm text-muted-foreground">
              <span>Page {assigneePage + 1}</span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={assigneePage === 0 || usersLoading}
                  onClick={() =>
                    setAssigneePage((current) => Math.max(0, current - 1))
                  }
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!hasNextAssigneePage || usersLoading}
                  onClick={() => setAssigneePage((current) => current + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {editor && (
        <RoleEditorDialog
          key={`${editor.mode}-${editor.role?.id ?? "new"}`}
          open
          onOpenChange={(open) => !open && setEditor(null)}
          mode={editor.mode}
          role={editor.role}
          permissions={permissions}
          centres={centres}
          manageableCentreIds={manageableCentreIds}
          nationalPermissionCodes={nationalPermissionCodes}
          permissionsByCentre={permissionsByCentre}
        />
      )}
      {archiveRole && (
        <ArchiveRoleDialog
          role={archiveRole}
          open
          pending={archive.isPending}
          onOpenChange={(open) => !open && setArchiveRole(null)}
          onSubmit={(reason) =>
            archive.mutate(
              { reason, version: archiveRole.version },
              {
                onSuccess: () => {
                  feedback.success(`${archiveRole.label} archived`);
                  setArchiveRole(null);
                },
                onError: (error: unknown) =>
                  feedback.errorFrom(error, {
                    title: "Could not archive this role",
                    description: "Try again.",
                  }),
              },
            )
          }
        />
      )}
      {assignmentUser && (
        <RoleAssignmentDialog
          open
          onOpenChange={(open) => !open && setAssignmentUser(null)}
          user={assignmentUser}
          roles={assignmentRoles}
          assignableRoles={assignableRoles}
          centres={centres}
          assignableCentreIds={assignableCentreIds}
          tourHostCentreIds={allRoleCatalogue.data?.tour_host_centre_ids}
          isCurrentUser={assignmentUser.id === currentUser?.id}
        />
      )}
    </div>
  );
}

function RoleDetail({
  role,
  permissions,
  canManage,
  canClone,
  canCreateNational,
  centres,
  onEdit,
  onClone,
  onArchive,
}: {
  role: RoleCatalogueItem;
  permissions: { code: string; module: string; description?: string | null }[];
  canManage: boolean;
  canClone: boolean;
  canCreateNational: boolean;
  centres: { id: string; name: string }[];
  onEdit: () => void;
  onClone: () => void;
  onArchive: () => void;
}) {
  const descriptionByCode = new Map(
    permissions.map((permission) => [
      permission.code,
      permission.description || permission.code,
    ]),
  );
  return (
    <Card className="settings-detail-card h-fit">
      <CardHeader className="border-b">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>{role.label}</CardTitle>
            <CardDescription className="mt-1">
              {role.description || "No description provided."}
            </CardDescription>
          </div>
          {role.is_system ? (
            <Badge variant="outline">Protected</Badge>
          ) : (
            <Badge variant="secondary">Custom</Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div>
            <p className="text-xs text-muted-foreground">Scope</p>
            <p className="mt-1 font-medium">
              {role.is_national
                ? "All centres"
                : (centres.find((centre) => centre.id === role.owner_centre_id)
                    ?.name ?? "Owning centre only")}
            </p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">People using it</p>
            <p className="mt-1 font-medium tabular-nums">
              {role.assigned_user_count}
            </p>
          </div>
        </div>
        <div>
          <h3 className="mb-2 font-medium">This role can</h3>
          <ul className="space-y-2 text-sm">
            {role.permission_codes.map((code) => (
              <li key={code} className="flex items-start gap-2">
                <Icon
                  name="check"
                  className="mt-0.5 size-4 shrink-0 text-[var(--action)]"
                />
                <span>{descriptionByCode.get(code) ?? moduleLabel(code)}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-border pt-4">
          {canManage && (
            <Button variant="outline" onClick={onEdit}>
              <Icon name="edit" /> Edit role
            </Button>
          )}
          {canClone && (
            <Button variant="secondary" onClick={onClone}>
              <Icon name="file" /> Clone role
            </Button>
          )}
          {canManage && !role.is_system && (
            <Button variant="destructive" onClick={onArchive}>
              Archive
            </Button>
          )}
        </div>
        {role.is_system && (
          <p className="flex items-start gap-2 text-sm text-muted-foreground">
            <Icon name="settings" className="mt-0.5 size-4 shrink-0" />
            Built-in roles cannot be edited. Clone one when you need a tailored
            role.
          </p>
        )}
        {!canManage && !role.is_system && (
          <p className="text-sm text-muted-foreground">
            You can view this role, but you cannot change roles outside your
            management scope.
          </p>
        )}
        {!canCreateNational && role.is_national && canManage && (
          <p className="text-sm text-muted-foreground">
            National role changes require national management access.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function ArchiveRoleDialog({
  role,
  open,
  pending,
  onOpenChange,
  onSubmit,
}: {
  role: RoleCatalogueItem;
  open: boolean;
  pending: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (reason: string) => void;
}) {
  const [reason, setReason] = React.useState("");
  const [showErrors, setShowErrors] = React.useState(false);
  const canSubmit = reason.trim().length >= 5 && !pending;

  function submit() {
    setShowErrors(true);
    if (canSubmit) onSubmit(reason.trim());
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => !pending && onOpenChange(value)}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Archive {role.label}?</DialogTitle>
          <DialogDescription>
            Archiving stops new assignments. Existing active assignments must be
            removed first.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="archive-reason">
            Why is this role no longer needed?
          </Label>
          <Textarea
            id="archive-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="This is saved in activity history."
            rows={3}
            maxLength={500}
            minLength={5}
            required
            aria-invalid={showErrors && reason.trim().length < 5}
          />
          {showErrors && reason.trim().length < 5 && (
            <p className="text-xs text-destructive" role="alert">
              Explain change with at least 5 characters.
            </p>
          )}
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={pending}
          >
            Keep role
          </Button>
          <Button variant="destructive" onClick={submit} disabled={pending}>
            {pending ? "Archiving…" : "Archive role"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
