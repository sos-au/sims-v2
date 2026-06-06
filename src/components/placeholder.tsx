'use client'

/** Placeholder screen — faithful port of the prototype's Placeholder. */
import Link from 'next/link'
import { Icon } from '@/components/icon'

const META: Record<string, { icon: string; title: string; desc: string }> = {
  sangat: {
    icon: 'sangat',
    title: 'Sangat',
    desc: 'The broader community membership list — members can exist without being sevadars, grouped into families.',
  },
  assignments: {
    icon: 'assign',
    title: 'Assignments',
    desc: 'Roster sevadars into areas for a specific event and track demand versus assigned.',
  },
  attendance: {
    icon: 'attendance',
    title: 'Attendance',
    desc: 'Door check-in at an event, optimised for tablet. Tap to cycle each sevadar through arrived states.',
  },
  reports: {
    icon: 'reports',
    title: 'Reports & Allocation',
    desc: 'Attendance summaries, seva reports and allocation-gap reports. Export to CSV and PDF.',
  },
  settings: {
    icon: 'settings',
    title: 'Settings',
    desc: 'Roles & permissions, centres, seva areas, and system configuration.',
  },
}

export function Placeholder({ routeKey }: { routeKey: string }) {
  const meta = META[routeKey] ?? {
    icon: 'grid',
    title: 'Screen',
    desc: 'This module is part of the full SIMS scope.',
  }
  return (
    <div className="page fade-in">
      <div className="empty card card-pad" style={{ padding: '70px 30px' }}>
        <div
          style={{
            width: 64,
            height: 64,
            borderRadius: 16,
            background: 'var(--indigo-tint2)',
            color: 'var(--indigo)',
            display: 'grid',
            placeItems: 'center',
            margin: '0 auto 18px',
          }}
        >
          <Icon name={meta.icon} style={{ width: 30, height: 30 }} />
        </div>
        <h1 className="title" style={{ marginBottom: 8 }}>
          {meta.title}
        </h1>
        <p className="subtitle" style={{ margin: '0 auto 20px' }}>
          {meta.desc}
        </p>
        <div className="row" style={{ justifyContent: 'center', gap: 10 }}>
          <Link className="btn btn-ghost" href="/">
            Back to dashboard
          </Link>
          <Link className="btn btn-primary" href="/rotation">
            Open rotation planner
          </Link>
        </div>
        <p className="faint" style={{ fontSize: 12.5, marginTop: 24 }}>
          Designed screens: Dashboard · Sevadars · Assignments · Attendance · Waitlist · Rotation
          planner · Lead feedback
        </p>
      </div>
    </div>
  )
}
