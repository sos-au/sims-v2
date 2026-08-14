"use client";

/**
 * AuthGate — top-level guard for the (app) area. While /me loads it shows a
 * lightweight splash; a signed-in user with zero effective permissions (e.g. a
 * brand-new signup whose default VIEWER role has no centre scope) sees a
 * "pending role assignment" screen instead of the app. Everyone else passes
 * through to the normal shell.
 */
import * as React from "react";
import { useRouter } from "next/navigation";
import { setCsrfToken } from "@/lib/api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

function CenteredCard({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        minHeight: "100vh",
        display: "grid",
        placeItems: "center",
        padding: 24,
        background: "var(--paper, #f7f7f8)",
      }}
    >
      <div
        style={{
          maxWidth: 460,
          textAlign: "center",
          background: "white",
          border: "1px solid oklch(0.92 0.01 262)",
          borderRadius: 16,
          padding: "40px 32px",
          boxShadow: "0 1px 3px oklch(0 0 0 / 0.06)",
        }}
      >
        {children}
      </div>
    </div>
  );
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { isLoading, isError, hasNoAccess, fullName } = useCurrentUser();

  React.useEffect(() => {
    if (!isError) return;
    setCsrfToken(null);
    const next = `${window.location.pathname}${window.location.search}`;
    const params = new URLSearchParams();
    if (next !== "/") params.set("redirect_url", next);
    router.replace(`/sign-in${params.size ? `?${params}` : ""}`);
  }, [isError, router]);

  if (isLoading) {
    return (
      <CenteredCard>
        <div style={{ fontWeight: 700, fontSize: 18 }}>SIMS</div>
        <div style={{ marginTop: 8, color: "oklch(0.55 0.02 262)" }}>
          Loading your workspace…
        </div>
      </CenteredCard>
    );
  }

  if (isError) {
    return (
      <CenteredCard>
        <div style={{ fontWeight: 700, fontSize: 18 }}>SIMS</div>
        <div style={{ marginTop: 8, color: "oklch(0.55 0.02 262)" }}>
          Session expired. Redirecting to sign in...
        </div>
      </CenteredCard>
    );
  }

  if (hasNoAccess) {
    return (
      <CenteredCard>
        <div
          className="brand-mark"
          style={{ margin: "0 auto 16px", width: 48, height: 48 }}
        >
          S
        </div>
        <h1 style={{ fontSize: 20, fontWeight: 800, margin: 0 }}>
          Pending role assignment
        </h1>
        <p
          style={{
            marginTop: 12,
            color: "oklch(0.45 0.02 262)",
            lineHeight: 1.5,
          }}
        >
          {fullName ? `Hi ${fullName} — your` : "Your"} account is set up, but
          you don&apos;t have access to any centre yet. Please contact your
          administrator to be assigned a role.
        </p>
      </CenteredCard>
    );
  }

  return <>{children}</>;
}
