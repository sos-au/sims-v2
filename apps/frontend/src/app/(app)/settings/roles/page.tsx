"use client";

import * as React from "react";
import { toast } from "sonner";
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
import { useCentre } from "@/components/centre-context";
import { RoleAssignmentDialog } from "@/components/settings/role-assignment-dialog";
import { RoleEditorDialog } from "@/components/settings/role-editor-dialog";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useArchiveRole, useRoleCatalogue, useUsers } from "@/lib/roles-api";
import type { RoleCatalogueItem, UserRef } from "@/lib/api-types";

type EditorState = {
  mode: "create" | "edit" | "clone";
  role?: RoleCatalogueItem;
} | null;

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
    centreIds,
    isNational,
    user,
    isLoading: meLoading,
  } = useCurrentUser();
  const { centres } = useCentre();
  const catalogue = useRoleCatalogue();
  const canAssign = can("role.assign");
  const { data: users, isLoading: usersLoading } = useUsers(canAssign);
  const [selectedRoleId, setSelectedRoleId] = React.useState<string | null>(
    null,
  );
  const [editor, setEditor] = React.useState<EditorState>(null);
  const [archiveRole, setArchiveRole] =
    React.useState<RoleCatalogueItem | null>(null);
  const [assignmentUser, setAssignmentUser] = React.useState<UserRef | null>(
    null,
  );
  const [userSearch, setUserSearch] = React.useState("");

  const roles = catalogue.data?.roles ?? [];
  const selectedRole =
    roles.find((role) => role.id === selectedRoleId) ?? roles[0];
  const permissions = catalogue.data?.permissions ?? [];
  const archive = useArchiveRole(archiveRole?.id ?? "");
  const canCreateNational = canInCentre("role.manage", null);
  const canCreateCentre =
    isNational || centreIds.some((id) => canInCentre("role.manage", id));
  const manageableCentreIds = centres
    .filter((centre) => canInCentre("role.manage", centre.id))
    .map((centre) => centre.id);
  const assignableCentreIds = centres
    .filter((centre) => canInCentre("role.assign", centre.id))
    .map((centre) => centre.id);
  const nationalPermissionCodes = user?.national_permissions ?? [];
  const permissionsByCentre = user?.permissions_by_centre ?? {};
  const filteredUsers = (users ?? []).filter((user) =>
    user.name.toLowerCase().includes(userSearch.trim().toLowerCase()),
  );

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
    <div className="page field-sheet field-sheet-list fade-in">
      <header className="page-head mb-6">
        <div>
          <h1 className="title">Roles &amp; permissions</h1>
          <p className="subtitle max-w-2xl">
            Decide what people can do. Built-in roles are protected; custom
            roles make centre access easier to review.
          </p>
        </div>
        {can("role.manage") && canCreateCentre && (
          <Button onClick={() => setEditor({ mode: "create" })}>
            <Icon name="plus" /> Create custom role
          </Button>
        )}
      </header>

      {catalogue.isLoading && (
        <Card>
          <CardContent className="py-8 text-sm text-muted-foreground">
            Loading role catalogue…
          </CardContent>
        </Card>
      )}
      {catalogue.isError && (
        <Card>
          <CardContent className="py-8 text-sm text-destructive">
            Role catalogue could not load. Refresh page and try again.
          </CardContent>
        </Card>
      )}

      {!catalogue.isLoading && !catalogue.isError && (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.65fr)]">
          <Card className="min-w-0">
            <CardHeader className="border-b">
              <CardTitle>Role catalogue</CardTitle>
              <CardDescription>
                {roles.length} active roles. Select one to see its access and
                safeguards.
              </CardDescription>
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
                          className="text-left outline-none focus-visible:rounded focus-visible:ring-3 focus-visible:ring-ring/50"
                          onClick={() => setSelectedRoleId(role.id)}
                        >
                          <span className="block font-medium">
                            {role.label}
                          </span>
                          <span className="mt-0.5 block max-w-64 truncate text-xs text-muted-foreground">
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
                        {role.assigned_user_count}
                      </TableCell>
                      <TableCell>
                        {role.is_system ? (
                          <Badge variant="outline">Built in</Badge>
                        ) : (
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`Open actions for ${role.label}`}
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
            </CardContent>
          </Card>

          {selectedRole && (
            <RoleDetail
              role={selectedRole}
              permissions={permissions}
              canManage={selectedRole.can_edit}
              canClone={
                selectedRole.can_edit ||
                (selectedRole.is_national ? canCreateNational : canCreateCentre)
              }
              canCreateNational={canCreateNational}
              centres={centres}
              onEdit={() => setEditor({ mode: "edit", role: selectedRole })}
              onClone={() => setEditor({ mode: "clone", role: selectedRole })}
              onArchive={() => setArchiveRole(selectedRole)}
            />
          )}
        </div>
      )}

      {canAssign && (
        <Card className="mt-6">
          <CardHeader className="border-b sm:flex-row sm:items-end sm:justify-between">
            <div>
              <CardTitle>Assign access to people</CardTitle>
              <CardDescription>
                Give someone a complete role. Provisioning and password changes
                are in User management.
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
                onChange={(event) => setUserSearch(event.target.value)}
                placeholder="Find a person"
                className="pl-8"
              />
            </div>
          </CardHeader>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Person</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {usersLoading && (
                  <TableRow>
                    <TableCell
                      colSpan={2}
                      className="py-6 text-muted-foreground"
                    >
                      Loading people…
                    </TableCell>
                  </TableRow>
                )}
                {!usersLoading &&
                  filteredUsers.map((user) => (
                    <TableRow key={user.id}>
                      <TableCell className="font-medium">{user.name}</TableCell>
                      <TableCell className="text-right">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setAssignmentUser(user)}
                        >
                          <Icon name="assign" /> Manage access
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                {!usersLoading && filteredUsers.length === 0 && (
                  <TableRow>
                    <TableCell
                      colSpan={2}
                      className="py-6 text-muted-foreground"
                    >
                      No matching people.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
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
              { reason },
              {
                onSuccess: () => {
                  toast.success(`${archiveRole.label} archived`);
                  setArchiveRole(null);
                },
                onError: (error: unknown) =>
                  toast.error(
                    (error as { response?: { data?: { detail?: string } } })
                      ?.response?.data?.detail || "Could not archive this role",
                  ),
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
          roles={roles}
          centres={centres}
          assignableCentreIds={assignableCentreIds}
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
    <Card className="h-fit">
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
  const canSubmit = reason.trim().length >= 5 && !pending;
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
          />
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={pending}
          >
            Keep role
          </Button>
          <Button
            variant="destructive"
            onClick={() => onSubmit(reason.trim())}
            disabled={!canSubmit}
          >
            {pending ? "Archiving…" : "Archive role"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
