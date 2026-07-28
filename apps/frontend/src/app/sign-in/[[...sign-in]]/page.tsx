"use client";

import axios from "axios";
import * as React from "react";
import { useRouter } from "next/navigation";
import api, { applyAuthenticatedSession } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

interface LoginResponse {
  csrf_token: string;
}

function redirectTarget(): string {
  const params = new URLSearchParams(window.location.search);
  const target = params.get("redirect_url");
  if (!target || !target.startsWith("/") || target.startsWith("//")) return "/";
  return target;
}

export default function SignInPage() {
  const router = useRouter();
  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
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
        router.replace(redirectTarget());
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
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="mb-8 text-center">
          <div className="brand-mark mx-auto mb-4">S</div>
          <h1 className="text-2xl font-bold text-brand-navy">SIMS</h1>
          <p className="mt-1 text-sm text-slate-500">
            Sevadar Information Management System
          </p>
        </div>
        <form className="space-y-4" onSubmit={onSubmit}>
          <div className="space-y-1.5">
            <label
              className="text-sm font-medium text-slate-700"
              htmlFor="username"
            >
              Username
            </label>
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
          <div className="space-y-1.5">
            <label
              className="text-sm font-medium text-slate-700"
              htmlFor="password"
            >
              Password
            </label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>
          {error && (
            <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
              {error}
            </p>
          )}
          <Button className="h-10 w-full" disabled={isPending} type="submit">
            {isPending ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      </div>
    </div>
  );
}
