"use client";

import * as React from "react";
import { usePathname } from "next/navigation";
import { CentreProvider } from "@/components/centre-context";
import { MfaChallengeHost } from "@/components/auth/mfa-challenge-host";
import { AuthGate } from "@/components/shell/auth-gate";
import { Sidebar } from "@/components/shell/sidebar";
import { Topbar } from "@/components/shell/topbar";

function ShellChrome({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = React.useState(false);
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const pathname = usePathname();
  const showTopbar = pathname !== "/check-in";

  return (
    <div
      className={
        "sims-shell" +
        (collapsed ? " collapsed" : "") +
        (mobileOpen ? " mobile-open" : "")
      }
    >
      <Sidebar
        collapsed={collapsed}
        onNavigate={() => setMobileOpen(false)}
        onToggle={() => setCollapsed((c) => !c)}
      />
      <div className="sidebar-backdrop" onClick={() => setMobileOpen(false)} />
      <div className="main">
        {showTopbar && <Topbar onMenu={() => setMobileOpen((o) => !o)} />}
        <div className="content field-sheet app-field-sheet" tabIndex={0}>
          {children}
        </div>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <CentreProvider>
      <AuthGate>
        <ShellChrome>{children}</ShellChrome>
        <MfaChallengeHost />
      </AuthGate>
    </CentreProvider>
  );
}
