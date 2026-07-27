'use client'

import * as React from 'react'
import { usePathname } from 'next/navigation'
import { CentreProvider } from '@/components/centre-context'
import { AuthGate } from '@/components/shell/auth-gate'
import { Sidebar } from '@/components/shell/sidebar'
import { Topbar } from '@/components/shell/topbar'

function ShellChrome({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = React.useState(false)
  const [mobileOpen, setMobileOpen] = React.useState(false)
  const pathname = usePathname()

  // Close the mobile drawer whenever the route changes.
  React.useEffect(() => {
    setMobileOpen(false)
  }, [pathname])

  return (
    <div
      className={
        'sims-shell' + (collapsed ? ' collapsed' : '') + (mobileOpen ? ' mobile-open' : '')
      }
    >
      <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} />
      <div className="sidebar-backdrop" onClick={() => setMobileOpen(false)} />
      <div className="main">
        <Topbar onMenu={() => setMobileOpen((o) => !o)} />
        <div className="content">{children}</div>
      </div>
    </div>
  )
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <CentreProvider>
      <AuthGate>
        <ShellChrome>{children}</ShellChrome>
      </AuthGate>
    </CentreProvider>
  )
}
