'use client'

/**
 * Sevadars list — faithful port of screen-sevadars.jsx, wired to the live
 * /sevadars API (centre-scoped, category filter + search). Whole row links to
 * the full-page profile.
 */
import * as React from 'react'
import { useRouter } from 'next/navigation'
import { Icon } from '@/components/icon'
import { Avatar, Badge, GenderTag, fullName, isLeadRole, roleLabel } from '@/components/primitives'
import { useCentre } from '@/components/centre-context'
import { useSevadars } from '@/lib/people-api'
import type { Sevadar } from '@/lib/api-types'

const CATEGORIES = ['All', 'Satsang', 'Property', 'Tour', 'Administration']
const STATUSES = ['All', 'ACTIVE', 'INACTIVE', 'BLOCKED', 'PENDING']
const STATUS_LABEL: Record<string, string> = {
  All: 'All',
  ACTIVE: 'Active',
  INACTIVE: 'Inactive',
  BLOCKED: 'Blocked',
  PENDING: 'Pending',
}
const PAGE_SIZE = 50

function fmtPhone(p?: string | null) {
  if (!p) return ''
  const d = p.replace(/\s/g, '')
  if (/^04\d{8}$/.test(d)) return d.slice(0, 4) + ' ' + d.slice(4, 7) + ' ' + d.slice(7)
  return p
}

function statusBadge(s: string) {
  const label = STATUS_LABEL[s] ?? s
  if (s === 'ACTIVE') return <Badge kind="gray" dot="var(--indigo)">{label}</Badge>
  if (s === 'BLOCKED') return <Badge kind="gray" dot="var(--danger)">{label}</Badge>
  return <Badge kind="gray" dot="var(--ink-faint)">{label}</Badge>
}

export default function SevadarsPage() {
  const router = useRouter()
  const { centre, centreId } = useCentre()
  const [q, setQ] = React.useState('')
  const [debounced, setDebounced] = React.useState('')
  const [cat, setCat] = React.useState('All')
  const [status, setStatus] = React.useState('All')
  const [page, setPage] = React.useState(0)

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300)
    return () => clearTimeout(t)
  }, [q])

  // Any filter/search change resets to the first page.
  React.useEffect(() => setPage(0), [debounced, cat, status, centreId])

  const { data, isLoading, isFetching } = useSevadars({
    centreId,
    category: cat,
    search: debounced,
    status,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  })
  const items: Sevadar[] = data?.items ?? []
  const total = data?.total ?? 0
  const rangeStart = total === 0 ? 0 : page * PAGE_SIZE + 1
  const rangeEnd = Math.min(total, (page + 1) * PAGE_SIZE)

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? '…'} Centre</div>
          <h1 className="title">Sevadars</h1>
          <p className="subtitle">
            {data?.total ?? 0} sevadars on active records. Every sevadar is a member of the sangat
            first.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <button className="btn btn-ghost">
            <Icon name="download" /> Export
          </button>
          <button className="btn btn-primary">
            <Icon name="plus" /> Add sevadar
          </button>
        </div>
      </div>

      {/* toolbar */}
      <div
        className="card card-pad"
        style={{ display: 'flex', gap: 14, alignItems: 'center', marginBottom: 16, flexWrap: 'wrap' }}
      >
        <div className="searchbar" style={{ maxWidth: 320, flex: '1 1 240px' }}>
          <Icon name="search" />
          <input
            placeholder="Search name, ID or area…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <div className="seg">
          {STATUSES.map((s) => (
            <button key={s} className={status === s ? 'on' : ''} onClick={() => setStatus(s)}>
              {STATUS_LABEL[s]}
            </button>
          ))}
        </div>
        <div className="row" style={{ gap: 7, flexWrap: 'wrap' }}>
          {CATEGORIES.map((c) => (
            <button
              key={c}
              onClick={() => setCat(c)}
              className={'chip' + (cat === c ? ' on' : '')}
            >
              {c}
            </button>
          ))}
        </div>
        <span className="muted grow" style={{ flex: 1, textAlign: 'right', fontSize: 13, fontWeight: 600 }}>
          {total.toLocaleString()} results
        </span>
      </div>

      {/* table */}
      <div className="card" style={{ overflow: 'hidden' }}>
        <table className="tbl">
          <thead>
            <tr>
              <th style={{ width: '24%' }}>Sevadar</th>
              <th>Seva area</th>
              <th>Status</th>
              <th>Phone</th>
              <th style={{ width: 40 }}></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', padding: '32px', cursor: 'default' }}>
                  <span className="faint">Loading sevadars…</span>
                </td>
              </tr>
            )}
            {!isLoading && items.length === 0 && (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', padding: '32px', cursor: 'default' }}>
                  <span className="faint">No sevadars match these filters.</span>
                </td>
              </tr>
            )}
            {items.map((s) => {
              const name = fullName(s.first_name, s.last_name)
              return (
                <tr key={s.id} onClick={() => router.push(`/sevadars/${s.id}`)}>
                  <td>
                    <div className="row" style={{ gap: 11 }}>
                      <Avatar name={name} size={36} />
                      <div style={{ minWidth: 0 }}>
                        <div className="row" style={{ gap: 7 }}>
                          <span style={{ fontWeight: 700, color: 'var(--ink)' }}>{name}</span>
                          <GenderTag g={s.gender} />
                          {isLeadRole(s.role) && (
                            <Badge kind="indigo">{roleLabel(s.role)}</Badge>
                          )}
                        </div>
                        <div className="faint" style={{ fontSize: 12 }}>
                          {s.id.slice(0, 8)}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td>
                    <div style={{ fontWeight: 600, color: 'var(--ink)' }}>
                      {s.current_seva?.area ?? '—'}
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      {s.current_seva
                        ? `${s.current_seva.category} · ${s.current_seva.sub_area ?? ''}`
                        : 'No active seva'}
                    </div>
                  </td>
                  <td>{statusBadge(s.status)}</td>
                  <td>
                    <span
                      className="row"
                      style={{ gap: 7, fontSize: 13, fontWeight: 600, color: 'var(--ink-soft)' }}
                    >
                      <Icon name="phone" style={{ width: 14, height: 14, color: 'var(--ink-faint)' }} />
                      {fmtPhone(s.mobile) || '—'}
                    </span>
                  </td>
                  <td>
                    <Icon name="chevRight" style={{ width: 17, height: 17, color: 'var(--ink-faint)' }} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* pagination */}
      {total > PAGE_SIZE && (
        <div className="row" style={{ justifyContent: 'space-between', marginTop: 16 }}>
          <span className="muted" style={{ fontSize: 13 }}>
            Showing <b className="tnum">{rangeStart.toLocaleString()}</b>–
            <b className="tnum">{rangeEnd.toLocaleString()}</b> of{' '}
            <b className="tnum">{total.toLocaleString()}</b>
            {isFetching && <span className="faint"> · loading…</span>}
          </span>
          <div className="row" style={{ gap: 8 }}>
            <button
              className="btn btn-ghost btn-sm"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Previous
            </button>
            <button
              className="btn btn-ghost btn-sm"
              disabled={rangeEnd >= total}
              onClick={() => setPage((p) => p + 1)}
            >
              Next <Icon name="chevRight" style={{ width: 15, height: 15 }} />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
