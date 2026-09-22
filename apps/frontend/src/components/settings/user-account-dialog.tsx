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
import type { UserDirectoryItem } from "@/lib/api-types";
import {
  useResetUserPassword,
  useUpdateUserStatus,
} from "@/lib/user-management-api";

interface UserAccountDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  user: UserDirectoryItem;
  canManagePassword: boolean;
  canManageStatus: boolean;
  isCurrentUser: boolean;
}

function errorMessage(error: unknown, fallback: string) {
  return normalizeApiError(error, {
    title: "Request failed",
    description: fallback,
  }).description;
}

export function UserAccountDialog({
  open,
  onOpenChange,
  user,
  canManagePassword,
  canManageStatus,
  isCurrentUser,
}: UserAccountDialogProps) {
  const reset = useResetUserPassword(user.id);
  const updateStatus = useUpdateUserStatus(user.id);
  const [password, setPassword] = React.useState("");
  const [confirmation, setConfirmation] = React.useState("");
  const [statusReason, setStatusReason] = React.useState("");
  const [showErrors, setShowErrors] = React.useState(false);
  const [showStatusError, setShowStatusError] = React.useState(false);
  const passwordValid = password.length >= 15;
  const passwordsMatch = password === confirmation;
  const canSubmit =
    canManagePassword && passwordValid && passwordsMatch && !reset.isPending;

  function updateAccountStatus() {
    const isActive = !user.is_active;
    if (statusReason.trim().length < 5) {
      setShowStatusError(true);
      feedback.error(
        "Enter at least 5 characters explaining this status change.",
      );
      return;
    }
    updateStatus.mutate(
      { is_active: isActive, reason: statusReason.trim() },
      {
        onSuccess: () => {
          feedback.success(
            isActive ? "Account reactivated." : "Account deactivated.",
          );
          onOpenChange(false);
        },
        onError: (error: unknown) =>
          feedback.error(
            errorMessage(error, "Could not change this account status."),
          ),
      },
    );
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    setShowErrors(true);
    if (!canSubmit) return;
    reset.mutate(
      { new_password: password },
      {
        onSuccess: () => {
          feedback.success(
            "Password reset. Existing sessions were signed out.",
          );
          setPassword("");
          setConfirmation("");
          setShowErrors(false);
        },
        onError: (error: unknown) =>
          feedback.error(errorMessage(error, "Could not reset this password.")),
      },
    );
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(value) =>
        !reset.isPending && !updateStatus.isPending && onOpenChange(value)
      }
    >
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Manage account</DialogTitle>
          <DialogDescription>
            Review identity details and reset the local password for this
            person.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2 rounded-lg border border-border bg-muted/30 p-4">
          <p className="font-medium">{user.name}</p>
          <p className="text-sm text-foreground/70">@{user.username}</p>
          {user.email && (
            <p className="text-sm text-foreground/70">{user.email}</p>
          )}
          <p className="text-sm">
            Account status: {user.is_active ? "Active" : "Deactivated"}
          </p>
        </div>
        <form onSubmit={submit} className="space-y-4">
          <div>
            <h3 className="font-medium">Reset password</h3>
            <p className="text-sm text-foreground/70">
              {canManagePassword
                ? "This signs out all current sessions. Use an approved secure channel to share the new password."
                : "You need user.write permission to reset this password."}
            </p>
          </div>
          <fieldset
            disabled={!canManagePassword || reset.isPending}
            className="grid gap-4 sm:grid-cols-2"
          >
            <div className="space-y-2">
              <Label htmlFor="reset-user-password">New password</Label>
              <Input
                id="reset-user-password"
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
                    ? "reset-user-password-error"
                    : undefined
                }
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="reset-user-password-confirm">
                Confirm password
              </Label>
              <Input
                id="reset-user-password-confirm"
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
                    ? "reset-user-password-confirm-error"
                    : undefined
                }
              />
            </div>
          </fieldset>
          {canManagePassword && showErrors && !passwordValid && (
            <p
              id="reset-user-password-error"
              className="text-xs text-destructive"
              role="alert"
            >
              Password must contain at least 15 characters.
            </p>
          )}
          {canManagePassword &&
            showErrors &&
            passwordValid &&
            !passwordsMatch && (
              <p
                id="reset-user-password-confirm-error"
                className="text-xs text-destructive"
                role="alert"
              >
                Passwords do not match.
              </p>
            )}
          {canManageStatus && (
            <div className="space-y-3 rounded-lg border border-border p-4">
              <div>
                <h3 className="font-medium">Account access</h3>
                <p className="text-sm text-foreground/70">
                  Deactivation signs out all current sessions. It does not
                  remove role history.
                </p>
              </div>
              <div className="space-y-2">
                <Label htmlFor="user-status-reason">Reason</Label>
                <Input
                  id="user-status-reason"
                  value={statusReason}
                  onChange={(event) => setStatusReason(event.target.value)}
                  placeholder="Explain this access change"
                  required
                  minLength={5}
                  maxLength={500}
                  aria-invalid={
                    showStatusError && statusReason.trim().length < 5
                  }
                  aria-describedby={
                    showStatusError && statusReason.trim().length < 5
                      ? "user-status-reason-error"
                      : undefined
                  }
                  disabled={isCurrentUser || updateStatus.isPending}
                />
                {showStatusError && statusReason.trim().length < 5 && (
                  <p
                    id="user-status-reason-error"
                    className="text-xs text-destructive"
                    role="alert"
                  >
                    Enter at least 5 characters.
                  </p>
                )}
              </div>
              <Button
                type="button"
                variant={user.is_active ? "destructive" : "outline"}
                disabled={isCurrentUser || updateStatus.isPending}
                onClick={updateAccountStatus}
              >
                {updateStatus.isPending
                  ? "Updating…"
                  : user.is_active
                    ? "Deactivate account"
                    : "Reactivate account"}
              </Button>
              {isCurrentUser && (
                <p className="text-xs text-foreground/70">
                  You cannot deactivate your own account.
                </p>
              )}
            </div>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
            >
              Close
            </Button>
            <Button
              type="submit"
              disabled={!canManagePassword || reset.isPending}
            >
              {reset.isPending ? "Resetting…" : "Reset password"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
