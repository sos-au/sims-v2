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
import { useCreateUser } from "@/lib/user-management-api";
import api from "@/lib/api";
import { useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import type { RoleCatalogueItem, UserRoleAssignment } from "@/lib/api-types";

interface UserCreateDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  centres: { id: string; name: string }[];
  isNational: boolean;
  centreSearch: string;
  onCentreSearch: (value: string) => void;
  assignableRoles?: RoleCatalogueItem[];
  tourHostCentreIds?: string[];
}

function errorMessage(error: unknown, fallback: string) {
  return normalizeApiError(error, {
    title: "Request failed",
    description: fallback,
  }).description;
}

export function UserCreateDialog({
  open,
  onOpenChange,
  centres,
  isNational,
  centreSearch,
  onCentreSearch,
  assignableRoles = [],
  tourHostCentreIds = [],
}: UserCreateDialogProps) {
  const create = useCreateUser();
  const qc = useQueryClient();
  const [username, setUsername] = React.useState("");
  const [email, setEmail] = React.useState("");
  const [firstName, setFirstName] = React.useState("");
  const [lastName, setLastName] = React.useState("");
  const [centreId, setCentreId] = React.useState(centres[0]?.id ?? "");
  const [password, setPassword] = React.useState("");
  const [confirmation, setConfirmation] = React.useState("");
  const [roleId, setRoleId] = React.useState("");
  const [hostId, setHostId] = React.useState("");
  const hostOnly = assignableRoles.some(
    (role) => role.id === roleId && role.name === "TOUR_COORDINATOR",
  );
  const hosts = centres.filter((centre) =>
    tourHostCentreIds.includes(centre.id),
  );
  const selectedHostId = hosts.some((centre) => centre.id === hostId)
    ? hostId
    : "";
  const [showErrors, setShowErrors] = React.useState(false);
  const [assigningRole, setAssigningRole] = React.useState(false);
  const selectedCentreId = centres.some((centre) => centre.id === centreId)
    ? centreId
    : (centres[0]?.id ?? "");
  const passwordValid = password.length >= 15;
  const passwordsMatch = password === confirmation;
  const isPending = create.isPending || assigningRole;
  const canSubmit =
    username.trim().length >= 3 &&
    (hostOnly ? !!selectedHostId : isNational || !!selectedCentreId) &&
    passwordValid &&
    passwordsMatch &&
    !isPending;

  function clearForm() {
    setUsername("");
    setEmail("");
    setFirstName("");
    setLastName("");
    setCentreId(centres[0]?.id ?? "");
    setPassword("");
    setConfirmation("");
    setRoleId("");
    setHostId("");
    setShowErrors(false);
    setAssigningRole(false);
  }

  function handleOpenChange(value: boolean) {
    if (isPending) return;
    if (!value) clearForm();
    onOpenChange(value);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setShowErrors(true);
    if (!canSubmit) return;
    create.mutate(
      {
        username: username.trim(),
        email: email.trim() || null,
        first_name: firstName.trim() || null,
        last_name: lastName.trim() || null,
        centre_id: isNational
          ? null
          : hostOnly
            ? selectedHostId
            : selectedCentreId,
        password,
      },
      {
        onSuccess: async (created) => {
          if (roleId) {
            setAssigningRole(true);
            try {
              await api.post<UserRoleAssignment>(
                `/api/v1/users/${created.id}/roles`,
                {
                  role_id: roleId,
                  centre_id: hostOnly
                    ? selectedHostId
                    : isNational
                      ? null
                      : selectedCentreId || null,
                  grant_source: "ADMIN",
                  reason: "Assigned during account creation.",
                },
              );
              await Promise.all([
                qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
                qc.invalidateQueries({ queryKey: queryKeys.roleAssigneesBase }),
              ]);
              feedback.success("Account created and role assigned.");
            } catch {
              feedback.success("Account created.");
              feedback.error(
                "Role could not be assigned. Add it from Roles & permissions.",
              );
            } finally {
              setAssigningRole(false);
            }
          } else {
            feedback.success(
              "Account created. Give it a role before the person signs in.",
            );
          }
          clearForm();
          onOpenChange(false);
        },
        onError: (error: unknown) =>
          feedback.error(errorMessage(error, "Could not create this account.")),
      },
    );
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Create local account</DialogTitle>
          <DialogDescription>
            {isNational
              ? "Create sign-in details and optionally assign an initial role."
              : "Create sign-in details, centre access, and optionally an initial role together."}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="new-user-first-name">First name</Label>
              <Input
                id="new-user-first-name"
                value={firstName}
                onChange={(event) => setFirstName(event.target.value)}
                autoComplete="given-name"
                maxLength={100}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="new-user-last-name">Last name</Label>
              <Input
                id="new-user-last-name"
                value={lastName}
                onChange={(event) => setLastName(event.target.value)}
                autoComplete="family-name"
                maxLength={100}
              />
            </div>
          </div>
          {hostOnly && (
            <div className="space-y-2">
              <Label htmlFor="new-user-host">Assigned tour host</Label>
              <select
                id="new-user-host"
                className="w-full rounded-lg border px-2 py-1 text-sm"
                value={selectedHostId}
                onChange={(e) => setHostId(e.target.value)}
                required
              >
                <option value="">Choose a tour host</option>
                {hosts.map((host) => (
                  <option key={host.id} value={host.id}>
                    {host.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          {!isNational && !hostOnly && (
            <div className="space-y-2">
              <Label htmlFor="new-user-centre">Initial centre access</Label>
              <Input
                aria-label="Search initial centres"
                placeholder="Search centres"
                value={centreSearch}
                onChange={(event) => onCentreSearch(event.target.value)}
              />
              <select
                id="new-user-centre"
                className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3"
                value={selectedCentreId}
                onChange={(event) => setCentreId(event.target.value)}
                required
                aria-invalid={showErrors && !selectedCentreId}
              >
                <option value="">Choose a centre</option>
                {centres.map((centre) => (
                  <option key={centre.id} value={centre.id}>
                    {centre.name}
                  </option>
                ))}
              </select>
              {showErrors && !selectedCentreId && (
                <p className="text-xs text-destructive" role="alert">
                  Choose a centre for this account.
                </p>
              )}
            </div>
          )}
          {assignableRoles.length > 0 && (
            <div className="space-y-2">
              <Label htmlFor="new-user-role">
                Initial role{" "}
                <span className="text-muted-foreground font-normal">
                  (optional)
                </span>
              </Label>
              <select
                id="new-user-role"
                className="border-input bg-background focus-visible:border-ring focus-visible:ring-ring/50 h-8 w-full rounded-lg border px-2.5 text-sm outline-none focus-visible:ring-3"
                value={roleId}
                onChange={(event) => setRoleId(event.target.value)}
              >
                <option value="">No role — assign later</option>
                {assignableRoles.map((role) => (
                  <option key={role.id} value={role.id}>
                    {role.label}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="space-y-2">
            <Label htmlFor="new-user-username">Username</Label>
            <Input
              id="new-user-username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              minLength={3}
              maxLength={255}
              required
              aria-invalid={showErrors && username.trim().length < 3}
              aria-describedby={
                showErrors && username.trim().length < 3
                  ? "new-user-username-error"
                  : undefined
              }
            />
            {showErrors && username.trim().length < 3 && (
              <p
                id="new-user-username-error"
                className="text-xs text-destructive"
                role="alert"
              >
                Use at least 3 characters.
              </p>
            )}
          </div>
          <div className="space-y-2">
            <Label htmlFor="new-user-email">Email (optional)</Label>
            <Input
              id="new-user-email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              maxLength={255}
            />
          </div>
          <div className="rounded-lg border border-border bg-muted/30 p-3 text-sm text-muted-foreground">
            Use a unique passphrase with at least 15 characters. Do not include
            username. Share it through an approved secure channel.
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="new-user-password">Temporary password</Label>
              <Input
                id="new-user-password"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="new-password"
                minLength={15}
                maxLength={128}
                required
                aria-invalid={showErrors && !passwordValid}
                aria-describedby={
                  showErrors && !passwordValid
                    ? "new-user-password-error"
                    : undefined
                }
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="new-user-password-confirm">
                Confirm password
              </Label>
              <Input
                id="new-user-password-confirm"
                type="password"
                value={confirmation}
                onChange={(event) => setConfirmation(event.target.value)}
                autoComplete="new-password"
                minLength={15}
                maxLength={128}
                required
                aria-invalid={showErrors && !passwordsMatch}
                aria-describedby={
                  showErrors && !passwordsMatch
                    ? "new-user-password-confirm-error"
                    : undefined
                }
              />
            </div>
          </div>
          {showErrors && !passwordValid && (
            <p
              id="new-user-password-error"
              className="text-xs text-destructive"
              role="alert"
            >
              Password must contain at least 15 characters.
            </p>
          )}
          {showErrors && passwordValid && !passwordsMatch && (
            <p
              id="new-user-password-confirm-error"
              className="text-xs text-destructive"
              role="alert"
            >
              Passwords do not match.
            </p>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => handleOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isPending}>
              {assigningRole
                ? "Assigning role…"
                : create.isPending
                  ? "Creating…"
                  : "Create account"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
