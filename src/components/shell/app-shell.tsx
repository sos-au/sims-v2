'use client'

import * as React from 'react'
import { CentreProvider } from '@/components/centre-context'
import { AuthGate } from '@/components/shell/auth-gate'
import { Sidebar } from '@/components/shell/sidebar'
import { Topbar } from '@/components/shell/topbar'

function ShellChrome({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = React.useState(false)

  return (
    <div className={'sims-shell' + (collapsed ? ' collapsed' : '')}>
      <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} />
      <div className="main">
        <Topbar />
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
