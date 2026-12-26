"use client";

import * as React from "react";
import Paper from "@mui/material/Paper";
import { useRouter, useSearchParams } from "next/navigation";
import api, { setCsrfToken } from "@/lib/api";
import { normalizeApiError } from "@/lib/api-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InlineFeedback } from "@/components/feedback/inline-feedback";

const MIN_PASSWORD_LENGTH = 15;

function safeRedirectTarget(value: string | null): string {
  if (
    !value ||
    /[\u0000-\u001f\\]/.test(value) ||
    !value.startsWith("/") ||
    value.startsWith("//")
  ) {
    return "/sangat";
  }
  try {
    const parsed = new URL(value, window.location.origin);
    return parsed.origin === window.location.origin
      ? `${parsed.pathname}${parsed.search}${parsed.hash}`
      : "/sangat";
  } catch {
    return "/sangat";
  }
}

export default function ChangePasswordPage() {
  return (
    <React.Suspense fallback={null}>
      <ChangePasswordForm />
    </React.Suspense>
  );
}

function ChangePasswordForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [currentPassword, setCurrentPassword] = React.useState("");
  const [newPassword, setNewPassword] = React.useState("");
  const [confirmation, setConfirmation] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [isPending, setIsPending] = React.useState(false);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (newPassword.length < MIN_PASSWORD_LENGTH) {
      setError(
        `New password must be at least ${MIN_PASSWORD_LENGTH} characters.`,
      );
      return;
    }
    if (newPassword !== confirmation) {
      setError("New passwords do not match.");
      return;
    }
    setIsPending(true);
    try {
      await api.post("/api/v1/auth/password/change", {
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCsrfToken(null);
      const target = safeRedirectTarget(searchParams.get("redirect_url"));
      router.replace(`/sign-in?redirect_url=${encodeURIComponent(target)}`);
    } catch (changeError: unknown) {
      const normalized = normalizeApiError(changeError, {
        title: "Unable to change your password",
        description: "Try again.",
      });
      setError(
        normalized.status === 401
          ? "Your session has expired. Sign in again."
          : normalized.description,
      );
    } finally {
      setIsPending(false);
    }
  }

  return (
    <div className="auth-page">
      <Paper
        component="section"
        variant="outlined"
        className="auth-card"
        aria-labelledby="password-change-title"
      >
        <div className="auth-heading">
          <h1 id="password-change-title">Set a new password</h1>
          <p>Your account requires a new password before you continue.</p>
        </div>
        <form className="auth-form" onSubmit={onSubmit}>
          <div className="auth-field">
            <label htmlFor="current-password">Current password</label>
            <Input
              id="current-password"
              name="current_password"
              type="password"
              autoComplete="current-password"
              required
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
            />
          </div>
          <div className="auth-field">
            <label htmlFor="new-password">New password</label>
            <Input
              id="new-password"
              name="new_password"
              type="password"
              autoComplete="new-password"
              required
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
            />
          </div>
          <div className="auth-field">
            <label htmlFor="confirm-password">Confirm new password</label>
            <Input
              id="confirm-password"
              name="confirm_password"
              type="password"
              autoComplete="new-password"
              required
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
            />
          </div>
          {error && (
            <InlineFeedback
              variant="error"
              title="Could not change password"
              description={error}
            />
          )}
          <Button className="auth-submit" disabled={isPending} type="submit">
            {isPending ? "Changing password..." : "Change password"}
          </Button>
        </form>
      </Paper>
    </div>
  );
}
