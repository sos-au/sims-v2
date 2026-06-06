'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import {
  LayoutDashboard,
  Calendar,
  Users,
  ListOrdered,
  Building2,
} from 'lucide-react'
import { cn } from '@/lib/utils'

const navItems = [
  {
    label: 'Dashboard',
    href: '/dashboard',
    icon: LayoutDashboard,
  },
  {
    label: 'Rotation',
    href: '/dashboard/rotation',
    icon: Calendar,
  },
  {
    label: 'Sevadars',
    href: '/dashboard/sevadars',
    icon: Users,
  },
  {
    label: 'Waitlist',
    href: '/dashboard/waitlist',
    icon: ListOrdered,
  },
  {
    label: 'Centres',
    href: '/dashboard/centres',
    icon: Building2,
    adminOnly: true,
  },
]

interface SidebarProps {
  isAdmin?: boolean
}

export function Sidebar({ isAdmin = false }: SidebarProps) {
  const pathname = usePathname()

  const visibleItems = navItems.filter(
    (item) => !item.adminOnly || isAdmin
  )

  return (
    <aside className="flex flex-col w-64 min-h-screen bg-brand-navy text-white">
      {/* Logo / Brand */}
      <div className="flex items-center gap-2 px-6 py-5 border-b border-white/10">
        <div className="flex h-8 w-8 items-center justify-center rounded-md bg-brand-blue text-white font-bold text-sm">
          S
        </div>
        <div>
          <p className="font-semibold text-sm leading-none">SIMS</p>
          <p className="text-xs text-white/50 mt-0.5">Seva Management</p>
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 px-3 py-4 space-y-1">
        {visibleItems.map((item) => {
          const Icon = item.icon
          const isActive =
            item.href === '/dashboard'
              ? pathname === '/dashboard'
              : pathname.startsWith(item.href)

          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                'flex items-center gap-3 rounded-md px-3 py-2.5 text-sm font-medium transition-colors',
                isActive
                  ? 'bg-white/15 text-white'
                  : 'text-white/70 hover:bg-white/10 hover:text-white'
              )}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {item.label}
            </Link>
          )
        })}
      </nav>

      {/* Footer */}
      <div className="px-6 py-4 border-t border-white/10">
        <p className="text-xs text-white/30">RSSB Seva System</p>
      </div>
    </aside>
  )
}
