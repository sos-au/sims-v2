"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Icon } from "@/components/icon";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useUserDirectory,
  useUserProvisioningCentres,
} from "@/lib/user-management-api";
import type { UserDirectoryItem } from "@/lib/api-types";
import { UserAccountDialog } from "@/components/settings/user-account-dialog";
import { UserCreateDialog } from "@/components/settings/user-create-dialog";
import { useAllRoleCatalogue } from "@/lib/roles-api";

export default function UserManagementPage() {
  const PAGE_SIZE = 200;
  const {
    can,
    canInCentre,
    user: currentUser,
    isLoading: meLoading,
  } = useCurrentUser();
  const canRead = can(["user.read", "user.write", "user.delete"]);
  const canWrite = can("user.write");
  const canCreate = canWrite;
  const canAssign = can("role.assign");
  const canProvisionUnscoped =
    currentUser?.national_permissions?.includes("user.write") === true;
  const [search, setSearch] = React.useState("");
  const [provisioningCentreSearch, setProvisioningCentreSearch] =
    React.useState("");
  const [page, setPage] = React.useState(0);
  const deferredSearch = React.useDeferredValue(search.trim());
  const users = useUserDirectory(canRead, deferredSearch, page * PAGE_SIZE);
  const provisioningCentres = useUserProvisioningCentres(
    canWrite,
    provisioningCentreSearch.trim(),
  );
  const allRoleCatalogue = useAllRoleCatalogue(canAssign);
  const [createOpen, setCreateOpen] = React.useState(false);
  const [selectedUser, setSelectedUser] =
    React.useState<UserDirectoryItem | null>(null);
  const writableCentres = provisioningCentres.data ?? [];

  const nationalPermissionCodes = currentUser?.national_permissions ?? [];
  const permissionsByCentre = currentUser?.permissions_by_centre ?? {};
  const allCentres = provisioningCentres.data ?? [];
  const assignableCentreIds = allCentres
    .filter((centre) => canInCentre("role.assign", centre.id))
    .map((centre) => centre.id);
  const assignableRoles = (allRoleCatalogue.data?.roles ?? []).filter(
    (role) => {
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
        const ceiling = new Set([
          ...nationalPermissionCodes,
          ...(permissionsByCentre[centreId] ?? []),
        ]);
        return role.permission_codes.every((code) => ceiling.has(code));
      });
    },
  );
  const rawUsers = users.data ?? [];
  const displayUsers = rawUsers.slice(0, PAGE_SIZE);
  const hasNextPage = rawUsers.length > PAGE_SIZE && page * PAGE_SIZE < 100_000;

  if (meLoading) return null;

  if (!canRead) {
    return (
      <Card className="mx-auto mt-10 max-w-lg">
        <CardHeader>
          <CardTitle>User management is restricted</CardTitle>
          <CardDescription>
            Ask an administrator for permission to manage local accounts.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  return (
    <div className="page field-sheet field-sheet-list fade-in">
      <header className="page-head mb-6">
        <div>
          <h1 className="title">User Management</h1>
          <p className="subtitle">
            Create local accounts and recover access without changing centre
            roles.
          </p>
        </div>
        {canCreate && (
          <Button
            disabled={provisioningCentres.isError && !canProvisionUnscoped}
            onClick={() => setCreateOpen(true)}
          >
            <Icon name="plus" /> Create local account
          </Button>
        )}
      </header>

      <Card>
        <CardHeader className="gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <CardTitle>Accounts</CardTitle>
            <CardDescription>
              Password changes sign out all current sessions. Centre access
              lives in Roles &amp; permissions.
            </CardDescription>
          </div>
          <Input
            aria-label="Find an account"
            placeholder="Find by name, username or email"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(0);
            }}
            className="sm:max-w-xs"
          />
        </CardHeader>
        {canCreate && !canProvisionUnscoped && provisioningCentres.isError && (
          <div
            className="mx-6 mb-4 flex items-center justify-between gap-3 rounded-lg border border-destructive/40 px-3 py-3 text-sm text-destructive"
            role="alert"
          >
            <span>
              Centre list could not load. Try again before creating an account.
            </span>
            <Button
              variant="outline"
              size="sm"
              onClick={() => provisioningCentres.refetch()}
            >
              Try again
            </Button>
          </div>
        )}
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <Table className="min-w-[720px]">
              <TableHeader>
                <TableRow>
                  <TableHead>User</TableHead>
                  <TableHead>Username</TableHead>
                  <TableHead>Email</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.isLoading && (
                  <TableRow>
                    <TableCell
                      colSpan={5}
                      className="py-8 text-muted-foreground"
                    >
                      Loading accounts…
                    </TableCell>
                  </TableRow>
                )}
                {users.isError && (
                  <TableRow>
                    <TableCell
                      colSpan={5}
                      className="py-8 text-destructive"
                      role="alert"
                    >
                      <div className="flex items-center justify-center gap-3">
                        <span>Could not load accounts.</span>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => users.refetch()}
                        >
                          Try again
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                )}
                {!users.isLoading &&
                  !users.isError &&
                  displayUsers.length === 0 && (
                    <TableRow>
                      <TableCell
                        colSpan={5}
                        className="py-8 text-muted-foreground"
                      >
                        {search
                          ? "No matching accounts."
                          : "No accounts found."}
                      </TableCell>
                    </TableRow>
                  )}
                {!users.isLoading &&
                  !users.isError &&
                  displayUsers.map((user) => (
                    <TableRow key={user.id}>
                      <TableCell className="font-medium">{user.name}</TableCell>
                      <TableCell>{user.username}</TableCell>
                      <TableCell>{user.email ?? "Not recorded"}</TableCell>
                      <TableCell>
                        {user.is_active ? "Active" : "Deactivated"}
                      </TableCell>
                      <TableCell className="text-right">
                        {user.can_manage_password || user.can_manage_status ? (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setSelectedUser(user)}
                          >
                            <Icon name="settings" /> Manage account
                          </Button>
                        ) : (
                          <span className="text-sm text-muted-foreground">
                            View only
                          </span>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
              </TableBody>
            </Table>
          </div>
          <div className="flex items-center justify-between border-t border-border px-4 py-3 text-sm text-muted-foreground">
            <span>Page {page + 1}</span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page === 0 || users.isLoading}
                onClick={() => setPage((current) => Math.max(0, current - 1))}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={!hasNextPage || users.isLoading}
                onClick={() => setPage((current) => current + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <UserCreateDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        centres={writableCentres}
        isNational={canProvisionUnscoped}
        centreSearch={provisioningCentreSearch}
        onCentreSearch={setProvisioningCentreSearch}
        assignableRoles={assignableRoles}
        tourHostCentreIds={allRoleCatalogue.data?.tour_host_centre_ids}
      />
      {selectedUser && (
        <UserAccountDialog
          open
          onOpenChange={(open) => !open && setSelectedUser(null)}
          user={selectedUser}
          canManagePassword={selectedUser.can_manage_password === true}
          canManageStatus={selectedUser.can_manage_status === true}
          isCurrentUser={currentUser?.id === selectedUser.id}
        />
      )}
    </div>
  );
}
