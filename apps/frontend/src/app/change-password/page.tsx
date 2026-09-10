"use client";

import axios from "axios";
import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import api, { setCsrfToken } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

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
    } catch (changeError) {
      if (
        axios.isAxiosError(changeError) &&
        changeError.response?.status === 401
      ) {
        setError("Your session has expired. Sign in again.");
      } else if (
        axios.isAxiosError(changeError) &&
        typeof changeError.response?.data?.detail === "string"
      ) {
        setError(changeError.response.data.detail);
      } else {
        setError("Unable to change your password. Try again.");
      }
    } finally {
      setIsPending(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-heading">
          <h1>Set a new password</h1>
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
          {error && <p className="auth-error">{error}</p>}
          <Button className="auth-submit" disabled={isPending} type="submit">
            {isPending ? "Changing password..." : "Change password"}
          </Button>
        </form>
      </div>
    </div>
  );
}
