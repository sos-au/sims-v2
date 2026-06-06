'use client'

/**
 * Sidebar — faithful port of the prototype's app.jsx nav. Grouped sections,
 * active item driven by pathname, collapsible (the .collapsed class lives on
 * the shell wrapper), user chip footer.
 */
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { Icon } from '@/components/icon'
import { Avatar } from '@/components/primitives'
import { useWaitlistCount } from '@/lib/people-api'

interface NavItem {
  href: string
  label: string
  icon: string
  badge?: 'live' | number
}

interface NavSection {
  section: string
  items: NavItem[]
}

export function Sidebar({
  collapsed,
  onToggle,
}: {
  collapsed: boolean
  onToggle: () => void
}) {
  const pathname = usePathname()
  const waitlistCount = useWaitlistCount()

  const NAV: NavSection[] = [
    { section: 'Overview', items: [{ href: '/', label: 'Dashboard', icon: 'dashboard' }] },
    {
      section: 'People',
      items: [
        { href: '/sevadars', label: 'Sevadars', icon: 'people' },
        { href: '/sangat', label: 'Sangat', icon: 'sangat' },
        { href: '/waitlist', label: 'Waitlist', icon: 'waitlist', badge: waitlistCount },
      ],
    },
    {
      section: 'Seva',
      items: [
        { href: '/assignments', label: 'Assignments', icon: 'assign' },
        { href: '/attendance', label: 'Attendance', icon: 'attendance' },
        { href: '/reports', label: 'Allocation', icon: 'demand' },
      ],
    },
    {
      section: 'Rotation',
      items: [
        { href: '/rotation', label: 'Rotation planner', icon: 'rotation', badge: 'live' },
        { href: '/rotation', label: 'Lead feedback', icon: 'reports' },
      ],
    },
    {
      section: 'Admin',
      items: [
        { href: '/reports', label: 'Reports', icon: 'reports' },
        { href: '/settings', label: 'Settings', icon: 'settings' },
      ],
    },
  ]

  const isActive = (href: string) =>
    href === '/' ? pathname === '/' : pathname === href || pathname.startsWith(href + '/')

  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <div className="brand-mark">S</div>
        <div style={{ minWidth: 0 }}>
          <div className="brand-name">SIMS</div>
          <div className="brand-sub">Seva Information Mgmt</div>
        </div>
      </div>
      <button className="collapse-btn" onClick={onToggle} aria-label="Toggle sidebar">
        <Icon name="chevLeft" />
      </button>
      <nav style={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', paddingBottom: 8 }}>
        {NAV.map((grp) => (
          <div className="nav-section" key={grp.section}>
            <div className="nav-label">{grp.section}</div>
            {grp.items.map((it, i) => {
              const active = isActive(it.href)
              return (
                <Link
                  key={it.href + i}
                  href={it.href}
                  className={'nav-item' + (active ? ' active' : '')}
                  title={it.label}
                >
                  <Icon name={it.icon} />
                  <span className="nav-text">{it.label}</span>
                  {it.badge === 'live' && !collapsed && (
                    <span
                      title="Rotation in progress"
                      style={{
                        marginLeft: 'auto',
                        width: 8,
                        height: 8,
                        borderRadius: '50%',
                        background: 'oklch(0.62 0.13 158)',
                        boxShadow: '0 0 0 3px oklch(0.62 0.13 158 / 0.25)',
                      }}
                    />
                  )}
                  {typeof it.badge === 'number' && it.badge > 0 && !collapsed && (
                    <span className="nav-badge">{it.badge}</span>
                  )}
                </Link>
              )
            })}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <button className="nav-item" title="Account">
          <Avatar name="Dev user" size={28} />
          <span
            className="nav-text"
            style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.2 }}
          >
            <span style={{ fontWeight: 700, fontSize: 13, color: 'white' }}>Dev user</span>
            <span style={{ fontSize: 11, color: 'oklch(0.7 0.03 274)' }}>Coordinator</span>
          </span>
        </button>
      </div>
    </aside>
  )
}
