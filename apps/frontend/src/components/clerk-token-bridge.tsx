"use client";

import { useAuth } from "@clerk/nextjs";
import { useEffect } from "react";

/**
 * Exposes Clerk's session-token getter on `window.__clerkGetToken` so the axios
 * client (src/lib/api.ts) can attach `Authorization: Bearer <token>` to every
 * request. Must be rendered inside <ClerkProvider> (i.e. production auth mode).
 */
export function ClerkTokenBridge() {
  const { getToken } = useAuth();
  useEffect(() => {
    const w = window as typeof window & {
      __clerkGetToken?: () => Promise<string | null>;
    };
    w.__clerkGetToken = () => getToken();
    return () => {
      delete w.__clerkGetToken;
    };
  }, [getToken]);
  return null;
}
