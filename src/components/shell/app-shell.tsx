'use client'

import * as React from 'react'
import { CentreProvider } from '@/components/centre-context'
import { Sidebar } from '@/components/shell/sidebar'
import { Topbar } from '@/components/shell/topbar'

export function AppShell({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = React.useState(false)

  return (
    <CentreProvider>
      <div className={'sims-shell' + (collapsed ? ' collapsed' : '')}>
        <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} />
        <div className="main">
          <Topbar />
          <div className="content">{children}</div>
        </div>
      </div>
    </CentreProvider>
  )
}
