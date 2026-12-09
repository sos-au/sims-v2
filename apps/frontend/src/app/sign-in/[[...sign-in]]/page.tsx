"use client";

import * as React from "react";
import Paper from "@mui/material/Paper";
import IconButton from "@mui/material/IconButton";
import { useRouter } from "next/navigation";
import api, { applyAuthenticatedSession } from "@/lib/api";
import { normalizeApiError } from "@/lib/api-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Icon } from "@/components/icon";
import { InlineFeedback } from "@/components/feedback/inline-feedback";

interface LoginResponse {
  csrf_token: string;
  password_change_required?: boolean;
}
function redirectTarget(): string {
  const params = new URLSearchParams(window.location.search);
  const target = params.get("redirect_url");
  if (
    !target ||
    /[\u0000-\u001f\\]/.test(target) ||
    !target.startsWith("/") ||
    target.startsWith("//")
  ) {
    return "/sangat";
  }
  try {
    const parsed = new URL(target, window.location.origin);
    return parsed.origin === window.location.origin
      ? `${parsed.pathname}${parsed.search}${parsed.hash}`
      : "/sangat";
  } catch {
    return "/sangat";
  }
}

export default function SignInPage() {
  const router = useRouter();
  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [showPassword, setShowPassword] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [isPending, setIsPending] = React.useState(false);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setIsPending(true);
    try {
      const { data } = await api.post<LoginResponse>("/api/v1/auth/login", {
        username,
        password,
      });
      applyAuthenticatedSession(data.csrf_token);
      React.startTransition(() => {
        router.replace(
          data.password_change_required
            ? `/change-password?redirect_url=${encodeURIComponent(redirectTarget())}`
            : redirectTarget(),
        );
        router.refresh();
      });
    } catch (loginError: unknown) {
      const normalized = normalizeApiError(loginError, {
        title: "Sign-in failed",
        description: "Invalid username or password.",
      });
      setError(
        normalized.status === 429
          ? "Too many attempts. Try again later."
          : "Invalid username or password.",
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
        aria-label="SIMS sign in"
      >
        <div className="auth-heading">
          <h1>SIMS</h1>
          <p>Sevadar Information Management System</p>
        </div>
        <form className="auth-form" onSubmit={onSubmit}>
          <div className="auth-field">
            <label htmlFor="username">Username</label>
            <Input
              id="username"
              name="username"
              type="text"
              autoComplete="username"
              required
              value={username}
              onChange={(event) => setUsername(event.target.value)}
            />
          </div>
          <div className="auth-field">
            <label htmlFor="password">Password</label>
            <div className="auth-password-field">
              <Input
                id="password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                style={{ paddingInlineEnd: "3rem" }}
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
              <IconButton
                type="button"
                className="auth-password-toggle"
                size="small"
                sx={{
                  position: "absolute",
                  top: "50%",
                  right: 1,
                  transform: "translateY(-50%)",
                }}
                aria-label={showPassword ? "Hide secret" : "Show secret"}
                title={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((visible) => !visible)}
              >
                <Icon name={showPassword ? "eyeOff" : "eye"} />
              </IconButton>
            </div>
          </div>
          {error && (
            <InlineFeedback
              variant="error"
              title="Sign-in failed"
              description={error}
            />
          )}
          <Button className="auth-submit" disabled={isPending} type="submit">
            {isPending ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      </Paper>
    </div>
  );
}
