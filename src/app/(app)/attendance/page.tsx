'use client'

/**
 * Attendance dashboard — aggregated seva attendance for the current centre over
 * a selectable period. Shows totals, a monthly breakdown, top sevadars, and a
 * by-seva-area split. Filterable by period (presets or custom range) + area.
 */
import * as React from 'react'
import Link from 'next/link'
import { useCentre } from '@/components/centre-context'
import { useAttendanceDashboard } from '@/lib/attendance-api'
import type { AreaCount, MonthCount } from '@/lib/api-types'

type Preset = 'month' | '12m' | 'year' | 'all' | 'custom'

const inputStyle: React.CSSProperties = {
  height: 34,
  padding: '0 10px',
  borderRadius: 9,
  border: '1px solid var(--line)',
  background: 'var(--surface)',
  fontSize: 13,
  color: 'var(--ink)',
}

const PRESETS: { key: Preset; label: string }[] = [
  { key: 'month', label: 'This month' },
  { key: '12m', label: 'Last 12 months' },
  { key: 'year', label: 'This year' },
  { key: 'all', label: 'All time' },
  { key: 'custom', label: 'Custom' },
]

const ymd = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

function presetRange(p: Preset, from: string, to: string): { from: string | null; to: string | null } {
  const now = new Date()
  if (p === 'custom') return { from: from || null, to: to || null }
  if (p === 'all') return { from: null, to: null }
  if (p === 'month') return { from: ymd(new Date(now.getFullYear(), now.getMonth(), 1)), to: ymd(now) }
  if (p === 'year') return { from: `${now.getFullYear()}-01-01`, to: ymd(now) }
  return { from: ymd(new Date(now.getFullYear(), now.getMonth() - 11, 1)), to: ymd(now) } // 12m
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
function monthLabel(m: string): string {
  const [y, mo] = m.split('-')
  return `${MONTHS[Number(mo) - 1] ?? mo} ${y.slice(2)}`
}

export default function AttendanceDashboardPage() {
  const { centreId, centre } = useCentre()
  const [preset, setPreset] = React.useState<Preset>('12m')
  const [customFrom, setCustomFrom] = React.useState('')
  const [customTo, setCustomTo] = React.useState('')
  const [sevaAreaId, setSevaAreaId] = React.useState('')

  const { from, to } = presetRange(preset, customFrom, customTo)
  const { data, isLoading } = useAttendanceDashboard({
    centreId,
    from,
    to,
    sevaAreaId: sevaAreaId || null,
  })

  // Area dropdown options — captured from the "all areas" view so they stay
  // stable once the user drills into a single area.
  const [areaOpts, setAreaOpts] = React.useState<AreaCount[]>([])
  React.useEffect(() => {
    if (!sevaAreaId && data?.by_area?.length) setAreaOpts(data.by_area)
  }, [data, sevaAreaId])

  const total = data?.total_sessions ?? 0
  const months = data?.by_month ?? []
  const areas = data?.by_area ?? []
  const sevadars = data?.by_sevadar ?? []

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <h1 className="title">Attendance</h1>
          <p className="faint" style={{ fontSize: 13, margin: '4px 0 0' }}>
            Seva attendance{centre ? ` · ${centre.name}` : ''}
          </p>
        </div>
      </div>

      {/* filters */}
      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          {PRESETS.map((p) => (
            <button
              key={p.key}
              className={'chip' + (preset === p.key ? ' on' : '')}
              onClick={() => setPreset(p.key)}
            >
              {p.label}
            </button>
          ))}
          {preset === 'custom' && (
            <span className="row" style={{ gap: 6 }}>
              <input
                type="date"
                value={customFrom}
                onChange={(e) => setCustomFrom(e.target.value)}
                style={inputStyle}
              />
              <span className="faint">→</span>
              <input
                type="date"
                value={customTo}
                onChange={(e) => setCustomTo(e.target.value)}
                style={inputStyle}
              />
            </span>
          )}
          <span style={{ flex: 1 }} />
          {areaOpts.length > 0 && (
            <select value={sevaAreaId} onChange={(e) => setSevaAreaId(e.target.value)} style={inputStyle}>
              <option value="">All seva areas</option>
              {areaOpts
                .filter((a) => a.seva_area_id)
                .map((a) => (
                  <option key={a.seva_area_id} value={a.seva_area_id as string}>
                    {a.name}
                  </option>
                ))}
            </select>
          )}
        </div>
      </div>

      {/* headline stats */}
      <div className="row" style={{ gap: 14, flexWrap: 'wrap', marginBottom: 18 }}>
        <Stat label="Total seva sessions" value={total.toLocaleString()} />
        <Stat label="Sevadars attended" value={(data?.distinct_sevadars ?? 0).toLocaleString()} />
        <Stat label="Period" value={from ? `${from} → ${to ?? 'now'}` : 'All time'} small />
      </div>

      {/* monthly breakdown */}
      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 14 }}>
          Monthly breakdown
        </h2>
        {isLoading ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Loading…
          </p>
        ) : months.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No attendance in this period.
          </p>
        ) : (
          <MonthBars data={months} />
        )}
      </div>

      {/* breakdowns */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 18 }}>
        <Breakdown
          title="Top sevadars"
          total={total}
          rows={sevadars.map((s) => ({
            key: s.sevadar_id,
            label: s.name,
            value: s.sessions,
            href: `/sevadars/${s.sevadar_id}`,
          }))}
        />
        <Breakdown
          title="By seva area"
          total={total}
          rows={areas.map((a) => ({
            key: a.seva_area_id ?? 'general',
            label: a.name,
            value: a.sessions,
          }))}
        />
      </div>
    </div>
  )
}

function Stat({ label, value, small }: { label: string; value: React.ReactNode; small?: boolean }) {
  return (
    <div className="card card-pad" style={{ padding: '14px 18px', minWidth: 170, flex: '1 1 170px' }}>
      <div
        className="faint"
        style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em' }}
      >
        {label}
      </div>
      <div style={{ fontSize: small ? 14 : 24, fontWeight: 800, color: 'var(--ink)', marginTop: 6 }}>
        {value}
      </div>
    </div>
  )
}

function MonthBars({ data }: { data: MonthCount[] }) {
  const max = Math.max(1, ...data.map((d) => d.sessions))
  return (
    <div
      className="row"
      style={{ gap: 6, alignItems: 'flex-end', height: 180, overflowX: 'auto', paddingBottom: 4 }}
    >
      {data.map((m) => (
        <div
          key={m.month}
          className="col"
          style={{ alignItems: 'center', gap: 5, minWidth: 34, flexShrink: 0 }}
          title={`${m.month}: ${m.sessions.toLocaleString()}`}
        >
          <div style={{ fontSize: 10, color: 'var(--ink-faint)', fontWeight: 600 }}>{m.sessions}</div>
          <div
            style={{
              width: 22,
              height: Math.max(3, (m.sessions / max) * 128),
              background: 'var(--indigo)',
              borderRadius: '4px 4px 0 0',
            }}
          />
          <div style={{ fontSize: 9.5, color: 'var(--ink-faint)', whiteSpace: 'nowrap' }}>
            {monthLabel(m.month)}
          </div>
        </div>
      ))}
    </div>
  )
}

interface Row {
  key: string
  label: string
  value: number
  href?: string
}

function Breakdown({ title, rows, total }: { title: string; rows: Row[]; total: number }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <div className="card card-pad">
      <h2 className="sec" style={{ fontSize: 14, marginBottom: 12 }}>
        {title}
      </h2>
      {rows.length === 0 ? (
        <p className="faint" style={{ fontSize: 13, margin: 0 }}>
          No data for this period.
        </p>
      ) : (
        <div className="col" style={{ gap: 10 }}>
          {rows.map((r) => {
            const label = r.href ? (
              <Link href={r.href} style={{ fontWeight: 600, color: 'var(--ink)' }}>
                {r.label}
              </Link>
            ) : (
              <span style={{ fontWeight: 600, color: 'var(--ink)' }}>{r.label}</span>
            )
            return (
              <div key={r.key}>
                <div className="row" style={{ justifyContent: 'space-between', fontSize: 13, marginBottom: 3 }}>
                  {label}
                  <span className="faint tnum">
                    {r.value.toLocaleString()}
                    {total ? ` · ${Math.round((r.value / total) * 100)}%` : ''}
                  </span>
                </div>
                <div style={{ height: 6, borderRadius: 4, background: 'var(--surface-2)', overflow: 'hidden' }}>
                  <div style={{ width: `${(r.value / max) * 100}%`, height: '100%', background: 'var(--indigo)' }} />
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
