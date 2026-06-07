'use client'

/**
 * Rotation planner — INDEX. Lists the centre's rotation cycles in a table;
 * each row opens that cycle's board. "New rotation" launches the wizard.
 */
import * as React from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { Icon } from '@/components/icon'
import { Badge } from '@/components/primitives'
import { useCentre } from '@/components/centre-context'
import { useRotationCycles } from '@/lib/rotation-api'

const statusKind: Record<string, 'ok' | 'warn' | 'indigo' | 'gray'> = {
  DRAFT: 'gray',
  IN_REVIEW: 'indigo',
  CONFIRMED: 'ok',
  COMPLETE: 'ok',
}

function statusLabel(s: string) {
  return s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())
}

function fmtDate(d: string | null): string {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
}

export default function RotationIndexPage() {
  const { centre, centreId } = useCentre()
  const router = useRouter()
  const { data: cycles = [], isLoading } = useRotationCycles(centreId)

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? '…'} · Rotation</div>
          <h1 className="title">Rotation planner</h1>
          <p className="subtitle">
            Yearly seva rotations for this centre. Open one to work the board, or start a new one.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Link className="btn btn-primary" href="/rotation/new">
            <Icon name="plus" /> New rotation
          </Link>
        </div>
      </div>

      {isLoading ? (
        <div className="empty card card-pad" style={{ padding: '60px 30px' }}>
          <span className="faint">Loading rotations…</span>
        </div>
      ) : cycles.length === 0 ? (
        <div className="empty card card-pad" style={{ padding: '70px 30px', textAlign: 'center' }}>
          <h2 className="title" style={{ fontSize: 20, marginBottom: 8 }}>No rotations yet</h2>
          <p className="subtitle" style={{ margin: '0 auto 18px' }}>
            {centre?.name ?? 'This centre'} has no rotation cycles. Start one to roster sevadars and
            bring waitlist members into seva.
          </p>
          <Link className="btn btn-primary" href="/rotation/new">
            <Icon name="plus" /> New rotation
          </Link>
        </div>
      ) : (
        <div className="card" style={{ overflow: 'hidden' }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Rotation</th>
                <th style={{ width: 80 }}>Year</th>
                <th style={{ width: 130 }}>Status</th>
                <th style={{ width: 110, textAlign: 'center' }}>Sevadars</th>
                <th>Breakdown</th>
                <th style={{ width: 40 }}></th>
              </tr>
            </thead>
            <tbody>
              {cycles.map((c) => (
                <tr key={c.id} onClick={() => router.push(`/rotation/${c.id}`)}>
                  <td>
                    <b style={{ color: 'var(--ink)' }}>{c.name}</b>
                    <div className="faint" style={{ fontSize: 11.5 }}>
                      Opened {fmtDate(c.opens_at)}
                    </div>
                  </td>
                  <td className="tnum">{c.cycle_year}</td>
                  <td>
                    <Badge kind={statusKind[c.status] ?? 'gray'}>{statusLabel(c.status)}</Badge>
                  </td>
                  <td style={{ textAlign: 'center' }}>
                    <span className="tnum" style={{ fontWeight: 700 }}>{c.total_proposals}</span>
                    <span className="faint" style={{ fontSize: 11 }}>
                      {' '}· {c.confirmed_proposals} ✓
                    </span>
                  </td>
                  <td>
                    <span className="faint" style={{ fontSize: 12 }}>
                      {(['KEEP', 'ROTATE', 'NEW', 'DISCONTINUE'] as const)
                        .map((a) => `${a[0]}${a.slice(1).toLowerCase()} ${c.by_action?.[a] ?? 0}`)
                        .join(' · ')}
                    </span>
                  </td>
                  <td>
                    <Icon name="chevRight" style={{ width: 17, height: 17, color: 'var(--ink-faint)' }} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
