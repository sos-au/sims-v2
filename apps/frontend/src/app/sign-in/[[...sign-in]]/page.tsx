"use client";

import axios from "axios";
import * as React from "react";
import { useRouter } from "next/navigation";
import api, { applyAuthenticatedSession } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Icon } from "@/components/icon";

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
    } catch (loginError) {
      if (
        axios.isAxiosError(loginError) &&
        loginError.response?.status === 429
      ) {
        setError("Too many attempts. Try again later.");
      } else {
        setError("Invalid username or password.");
      }
    } finally {
      setIsPending(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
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
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
              <button
                type="button"
                className="auth-password-toggle"
                aria-label={showPassword ? "Hide secret" : "Show secret"}
                title={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((visible) => !visible)}
              >
                <Icon name={showPassword ? "eyeOff" : "eye"} />
              </button>
            </div>
          </div>
          {error && <p className="auth-error">{error}</p>}
          <Button className="auth-submit" disabled={isPending} type="submit">
            {isPending ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      </div>
    </div>
  );
}
