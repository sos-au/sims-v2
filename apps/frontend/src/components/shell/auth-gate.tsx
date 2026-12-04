"use client";

/**
 * AuthGate — top-level guard for the (app) area. While /me loads it shows a
 * lightweight splash; a signed-in user with zero effective permissions (e.g. a
 * newly created account that has not been given a role yet) sees a
 * "pending role assignment" screen instead of the app. Everyone else passes
 * through to the normal shell.
 */
import * as React from "react";
import { usePathname, useRouter } from "next/navigation";
import { setCsrfToken } from "@/lib/api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useImportCan } from "@/lib/hooks/use-import-can";
import { isTourWorkspacePath, landingPath } from "@/lib/landing-path";

function CenteredCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-card auth-card-centred">{children}</div>
    </div>
  );
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const {
    isLoading,
    isError,
    hasNoAccess,
    fullName,
    can,
    isQrOnly,
    isTourOnly,
  } = useCurrentUser();
  const canImport = useImportCan();
  const defaultPath = isTourOnly
    ? "/tour-eoi"
    : landingPath(can, isQrOnly, canImport);
  const settled = !isLoading && !isError && !hasNoAccess;
  const needsLandingRedirect =
    settled &&
    (isQrOnly
      ? pathname !== "/check-in"
      : isTourOnly
        ? !isTourWorkspacePath(pathname)
        : pathname === "/sangat" && defaultPath !== "/sangat");

  React.useEffect(() => {
    if (!isError) return;
    setCsrfToken(null);
    const next = `${window.location.pathname}${window.location.search}`;
    const params = new URLSearchParams();
    if (next !== "/") params.set("redirect_url", next);
    router.replace(`/sign-in${params.size ? `?${params}` : ""}`);
  }, [isError, router]);

  React.useEffect(() => {
    if (!needsLandingRedirect) return;
    router.replace(defaultPath);
  }, [defaultPath, needsLandingRedirect, router]);

  if (isLoading) {
    return (
      <CenteredCard>
        <h1 className="auth-status-title">SIMS</h1>
        <p className="auth-status-copy">Loading your workspace…</p>
      </CenteredCard>
    );
  }

  if (isError) {
    return (
      <CenteredCard>
        <h1 className="auth-status-title">SIMS</h1>
        <p className="auth-status-copy">
          Session expired. Redirecting to sign in…
        </p>
      </CenteredCard>
    );
  }

  if (hasNoAccess) {
    return (
      <CenteredCard>
        <h1 className="auth-card-title">Pending role assignment</h1>
        <p className="auth-card-copy">
          {fullName ? `Hi ${fullName} — your` : "Your"} account is set up, but
          you don&apos;t have access to any centre yet. Please contact your
          administrator to be assigned a role.
        </p>
      </CenteredCard>
    );
  }

  if (needsLandingRedirect) {
    return (
      <CenteredCard>
        <h1 className="auth-status-title">SIMS</h1>
        <p className="auth-status-copy">Opening your workspace…</p>
      </CenteredCard>
    );
  }

  return <>{children}</>;
}
