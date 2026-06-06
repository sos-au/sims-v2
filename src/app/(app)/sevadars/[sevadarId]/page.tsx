'use client'

/**
 * Sevadar profile — FULL PAGE (not a drawer), faithful port of the prototype's
 * Profile. Pulls the row from the centre-scoped list; detail-only fields that
 * the API does not yet expose (emergency contacts, certs, availability grid)
 * are rendered with the design layout and graceful placeholders.
 */
import * as React from 'react'
import Link from 'next/link'
import { useParams } from 'next/navigation'
import { Icon } from '@/components/icon'
import { Avatar, Badge, GenderTag, fullName, roleLabel } from '@/components/primitives'
import { useSevadar } from '@/lib/people-api'
import type { CertItem, CertStatus, SevadarDetail, SevaHistoryItem } from '@/lib/api-types'

const TABS = ['Overview', 'Skills & Certs', 'Availability', 'Seva history', 'ID & QR'] as const
type Tab = (typeof TABS)[number]

const STATUS_LABEL: Record<string, string> = {
  ACTIVE: 'Active',
  ON_LEAVE: 'On Leave',
  INACTIVE: 'Inactive',
}

function statusBadge(s: string) {
  const label = STATUS_LABEL[s] ?? s
  if (s === 'ACTIVE') return <Badge kind="gray" dot="var(--indigo)">{label}</Badge>
  if (s === 'ON_LEAVE') return <Badge kind="gray" dot="var(--warn)">{label}</Badge>
  return <Badge kind="gray" dot="var(--ink-faint)">{label}</Badge>
}

export default function SevadarProfilePage() {
  const params = useParams<{ sevadarId: string }>()
  const { data: s, isLoading, isError } = useSevadar(params.sevadarId)
  const [tab, setTab] = React.useState<Tab>('Overview')

  if (!s) {
    return (
      <div className="page page-wide fade-in">
        <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
          <Link className="btn btn-ghost btn-sm" href="/sevadars">
            <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> All sevadars
          </Link>
        </div>
        <div className="empty card card-pad" style={{ padding: '60px 30px' }}>
          <span className="faint">
            {isError ? 'Sevadar not found.' : isLoading ? 'Loading sevadar…' : 'Sevadar not found.'}
          </span>
        </div>
      </div>
    )
  }

  const centreName = s.centre_name ?? ''
  const name = fullName(s.first_name, s.last_name)
  const since = s.seva_continuous_start_date
    ? new Date(s.seva_continuous_start_date).getFullYear()
    : null

  return (
    <div className="page page-wide fade-in">
      {/* breadcrumb */}
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/sevadars">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> All sevadars
        </Link>
        <span className="faint">/</span>
        <span className="muted" style={{ fontWeight: 600 }}>
          {name}
        </span>
      </div>

      {/* header card */}
      <div className="card" style={{ overflow: 'hidden', marginBottom: 20 }}>
        <div style={{ background: 'oklch(0.32 0.035 274)', color: 'white', padding: '24px 28px 0' }}>
          <div className="row" style={{ gap: 18, paddingBottom: 20, alignItems: 'flex-start' }}>
            <Avatar name={name} size={84} square />
            <div className="grow" style={{ flex: 1 }}>
              <div className="row" style={{ gap: 10 }}>
                <h1 style={{ fontSize: 26, fontWeight: 800, margin: 0, letterSpacing: '-0.4px' }}>
                  {name}
                </h1>
                <GenderTag g={s.gender} />
              </div>
              <div
                className="row"
                style={{ gap: 14, marginTop: 8, fontSize: 13, color: 'oklch(0.82 0.02 274)', flexWrap: 'wrap' }}
              >
                <span>{s.id.slice(0, 8)}</span>
                {s.current_seva && (
                  <>
                    <span>·</span>
                    <span>
                      {s.current_seva.category} → {s.current_seva.area}
                    </span>
                  </>
                )}
                {since && (
                  <>
                    <span>·</span>
                    <span>Sevadar since {since}</span>
                  </>
                )}
              </div>
              <div className="row" style={{ gap: 8, marginTop: 14 }}>{statusBadge(s.status)}</div>
            </div>
            <div className="row" style={{ gap: 8 }}>
              <button className="btn btn-sm" style={{ color: 'white', background: 'oklch(0.42 0.05 274)' }}>
                <Icon name="edit" style={{ width: 15, height: 15 }} /> Edit
              </button>
              <button className="btn btn-sm" style={{ color: 'white', background: 'oklch(0.42 0.05 274)' }}>
                <Icon name="download" style={{ width: 15, height: 15 }} /> Export
              </button>
            </div>
          </div>
          <div className="tabs" style={{ borderBottom: 'none' }}>
            {TABS.map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className="tab"
                style={{
                  color: tab === t ? 'white' : 'oklch(0.72 0.03 274)',
                  borderBottomColor: tab === t ? 'oklch(0.7 0.1 274)' : 'transparent',
                }}
              >
                {t}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* body */}
      <div className="fade-in" key={tab}>
        {tab === 'Overview' && <Overview s={s} centreName={centreName} />}
        {tab === 'Skills & Certs' && (
          <SkillsCerts skills={s.skills ?? []} certificates={s.certificates ?? []} />
        )}
        {tab === 'Availability' && <Availability availability={s.availability} />}
        {tab === 'Seva history' && <SevaHistory s={s} />}
        {tab === 'ID & QR' && <IdQr s={s} name={name} centreName={centreName} />}
      </div>
    </div>
  )
}

function Section({
  title,
  children,
  action,
}: {
  title: string
  children: React.ReactNode
  action?: React.ReactNode
}) {
  return (
    <div style={{ marginBottom: 22 }}>
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 11 }}>
        <h2 className="sec" style={{ fontSize: 14 }}>
          {title}
        </h2>
        {action}
      </div>
      {children}
    </div>
  )
}

function Row({ label, value, icon }: { label: string; value: React.ReactNode; icon?: string }) {
  return (
    <div
      className="row"
      style={{ gap: 12, padding: '9px 0', borderBottom: '1px solid var(--line-soft)' }}
    >
      <span className="row faint" style={{ fontSize: 13, width: 150, gap: 8, flexShrink: 0 }}>
        {icon && <Icon name={icon} style={{ width: 15, height: 15 }} />}
        {label}
      </span>
      <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--ink)' }}>{value}</span>
    </div>
  )
}

function Overview({ s, centreName }: { s: SevadarDetail; centreName: string }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 28 }}>
      <div>
        <Section title="Personal details">
          <Row label="Full name" value={fullName(s.first_name, s.last_name)} icon="user" />
          <Row label="Gender" value={s.gender ?? '—'} />
          <Row label="Mobile" value={s.mobile ?? '—'} icon="phone" />
          <Row label="Email" value={s.email ?? '—'} icon="mail" />
          <Row label="Status" value={STATUS_LABEL[s.status] ?? s.status} />
          <Row label="Role" value={roleLabel(s.role)} />
          <Row label="Centre" value={centreName || '—'} icon="mapPin" />
          <Row
            label="Current seva"
            value={s.current_seva?.area ? s.current_seva.area : 'None'}
          />
        </Section>
      </div>
      <div>
        <Section title="Sangat membership">
          <div
            className="card card-pad"
            style={{ padding: '14px', background: 'var(--indigo-tint2)', borderColor: 'var(--indigo-tint)' }}
          >
            <div className="row" style={{ gap: 10 }}>
              <Icon name="sangat" style={{ color: 'var(--indigo)', width: 22, height: 22, flexShrink: 0 }} />
              <div>
                <div style={{ fontWeight: 700, fontSize: 13.5 }}>Member of the sangat</div>
                <div className="faint" style={{ fontSize: 12 }}>
                  Member ID {s.member_id.slice(0, 8)}
                </div>
              </div>
            </div>
          </div>
        </Section>
      </div>
    </div>
  )
}

const CERT_BADGE: Record<CertStatus, { kind: 'ok' | 'warn' | 'danger' | 'gray'; label: string }> = {
  VALID: { kind: 'ok', label: 'Valid' },
  EXPIRING: { kind: 'warn', label: 'Expiring' },
  EXPIRED: { kind: 'danger', label: 'Expired' },
  NONE: { kind: 'gray', label: 'No expiry' },
}

function fmtDate(iso: string | null) {
  if (!iso) return null
  const d = new Date(iso)
  return d.toLocaleDateString('en-AU', { day: '2-digit', month: 'short', year: 'numeric' })
}

function SkillsCerts({ skills, certificates }: { skills: string[]; certificates: CertItem[] }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 28 }}>
      <Section title="Skills">
        {skills.length === 0 ? (
          <div className="card card-pad">
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              No skills recorded for this sevadar.
            </p>
          </div>
        ) : (
          <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
            {skills.map((sk) => (
              <span key={sk} className="chip" style={{ cursor: 'default' }}>
                {sk}
              </span>
            ))}
          </div>
        )}
      </Section>

      <Section title="Certificates & licences">
        {certificates.length === 0 ? (
          <div className="card card-pad">
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              No certificates recorded for this sevadar.
            </p>
          </div>
        ) : (
          <div className="col" style={{ gap: 10 }}>
            {certificates.map((c, i) => {
              const badge = CERT_BADGE[c.status]
              const expiry = fmtDate(c.expiry_date)
              return (
                <div key={c.name + i} className="card card-pad" style={{ padding: '13px 15px' }}>
                  <div className="row" style={{ justifyContent: 'space-between', gap: 10 }}>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 700, fontSize: 13.5, color: 'var(--ink)' }}>
                        {c.name}
                      </div>
                      <div className="faint" style={{ fontSize: 12, marginTop: 3 }}>
                        {c.id_number ? `No. ${c.id_number}` : 'No reference'}
                        {expiry ? ` · expires ${expiry}` : ''}
                      </div>
                    </div>
                    <Badge kind={badge.kind}>{badge.label}</Badge>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </Section>
    </div>
  )
}

const WEEKDAYS: { code: string; label: string }[] = [
  { code: 'MON', label: 'Monday' },
  { code: 'TUE', label: 'Tuesday' },
  { code: 'WED', label: 'Wednesday' },
  { code: 'THU', label: 'Thursday' },
  { code: 'FRI', label: 'Friday' },
  { code: 'SAT', label: 'Saturday' },
  { code: 'SUN', label: 'Sunday' },
]

function Availability({ availability }: { availability: string[] }) {
  const set = new Set(availability)
  return (
    <Section title="Weekly availability">
      {availability.length === 0 ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No availability has been recorded for this sevadar.
          </p>
        </div>
      ) : (
        <div className="row" style={{ gap: 10, flexWrap: 'wrap' }}>
          {WEEKDAYS.map((d) => {
            const on = set.has(d.code)
            return (
              <div
                key={d.code}
                className="col"
                style={{
                  alignItems: 'center',
                  gap: 8,
                  padding: '14px 18px',
                  minWidth: 92,
                  borderRadius: 12,
                  border: '1px solid ' + (on ? 'var(--indigo-tint)' : 'var(--line)'),
                  background: on ? 'var(--indigo-tint2)' : 'var(--surface)',
                }}
              >
                <span
                  style={{
                    display: 'inline-grid',
                    placeItems: 'center',
                    width: 30,
                    height: 30,
                    borderRadius: 9,
                    background: on ? 'var(--indigo)' : 'var(--paper-2)',
                    color: on ? 'white' : 'var(--line-strong)',
                  }}
                >
                  <Icon name={on ? 'check' : 'x'} style={{ width: 17, height: 17 }} />
                </span>
                <span
                  style={{
                    fontSize: 12.5,
                    fontWeight: 700,
                    color: on ? 'var(--ink)' : 'var(--ink-faint)',
                  }}
                >
                  {d.label}
                </span>
              </div>
            )
          })}
        </div>
      )}
      <p className="faint" style={{ fontSize: 12.5, marginTop: 12 }}>
        Recorded at the day level. Wednesday availability is used by the rotation and waitlist
        modules to confirm mid-week seva.
      </p>
    </Section>
  )
}

function histYears(h: SevaHistoryItem): string {
  const sy = h.start_date ? new Date(h.start_date).getFullYear() : null
  const ey = h.end_date ? new Date(h.end_date).getFullYear() : null
  if (h.status === 'ACTIVE') return sy ? `${sy} – now` : 'Current'
  if (sy && ey) return sy === ey ? `${sy}` : `${sy} – ${ey}`
  if (sy) return `${sy}`
  return '—'
}

function SevaHistory({ s }: { s: SevadarDetail }) {
  const history = s.seva_history ?? []
  if (history.length === 0) {
    return (
      <Section title="Seva history">
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No seva history recorded for this sevadar.
          </p>
        </div>
      </Section>
    )
  }
  return (
    <Section title="Seva history">
      <div style={{ position: 'relative', paddingLeft: 26 }}>
        <div
          style={{ position: 'absolute', left: 6, top: 6, bottom: 14, width: 2, background: 'var(--line)' }}
        />
        {history.map((h, i) => {
          const active = h.status === 'ACTIVE'
          const areaLabel = [h.category, h.sub_area ?? h.area].filter(Boolean).join(' · ')
          return (
            <div key={i} style={{ position: 'relative', marginBottom: 18 }}>
              <span
                style={{
                  position: 'absolute',
                  left: -26,
                  top: 3,
                  width: 14,
                  height: 14,
                  borderRadius: '50%',
                  background: active ? 'var(--indigo)' : 'var(--surface)',
                  border: '2px solid ' + (active ? 'var(--indigo)' : 'var(--line-strong)'),
                }}
              />
              <div className="row" style={{ gap: 10 }}>
                <span style={{ fontWeight: 800, fontSize: 13.5, color: 'var(--ink)' }}>
                  {histYears(h)}
                </span>
                {active && <Badge kind="ok">Active</Badge>}
                {h.role && h.role !== 'SEVADAR' && (
                  <Badge kind="indigo">{roleLabel(h.role)}</Badge>
                )}
              </div>
              <div className="muted" style={{ fontSize: 13, marginTop: 3 }}>
                {areaLabel || 'Seva'} · {roleLabel(h.role)}
              </div>
            </div>
          )
        })}
      </div>
    </Section>
  )
}

function IdQr({ s, name, centreName }: { s: SevadarDetail; name: string; centreName: string }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 24 }}>
      <Section title="ID Card">
        <div
          style={{
            borderRadius: 16,
            overflow: 'hidden',
            boxShadow: 'var(--shadow)',
            background: 'oklch(0.32 0.035 274)',
            color: 'white',
          }}
        >
          <div style={{ padding: '16px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <div style={{ fontWeight: 800, fontSize: 15 }}>SIMS</div>
              <div style={{ fontSize: 10.5, color: 'oklch(0.75 0.03 274)' }}>RSSB Australia · Sevadar</div>
            </div>
            <Badge kind="gray">
              <Icon name="id" /> ID Active
            </Badge>
          </div>
          <div className="row" style={{ gap: 14, padding: '6px 18px 20px' }}>
            <Avatar name={name} size={62} square />
            <div>
              <div style={{ fontWeight: 800, fontSize: 17 }}>{name}</div>
              <div style={{ fontSize: 12, color: 'oklch(0.8 0.02 274)', marginTop: 3 }}>
                {s.id.slice(0, 8)}
              </div>
              <div style={{ fontSize: 12, color: 'oklch(0.8 0.02 274)' }}>
                {centreName} · {s.current_seva?.category ?? 'Sevadar'}
              </div>
            </div>
          </div>
        </div>
      </Section>
      <Section title="QR code">
        <div className="card card-pad" style={{ textAlign: 'center' }}>
          <div style={{ width: 150, height: 150, margin: '0 auto 12px' }}>
            <FakeQR seed={s.id} />
          </div>
          <div className="faint" style={{ fontSize: 12.5 }}>
            Scan at events for instant check-in
          </div>
          <button className="btn btn-ghost btn-sm" style={{ marginTop: 12 }}>
            <Icon name="download" /> Download QR
          </button>
        </div>
      </Section>
    </div>
  )
}

function FakeQR({ seed }: { seed: string }) {
  let h = 0
  for (let i = 0; i < seed.length; i++) h = (h * 33 + seed.charCodeAt(i)) >>> 0
  const n = 13
  const cells: React.ReactNode[] = []
  for (let y = 0; y < n; y++)
    for (let x = 0; x < n; x++) {
      h = (h * 1103515245 + 12345) & 0x7fffffff
      const on = (h >> 8) & 1
      const finder = (x < 3 && y < 3) || (x > n - 4 && y < 3) || (x < 3 && y > n - 4)
      if (on || finder) cells.push(<rect key={x + '-' + y} x={x} y={y} width="1" height="1" />)
    }
  return (
    <svg
      viewBox={`-1 -1 ${n + 2} ${n + 2}`}
      style={{ width: '100%', height: '100%', background: 'white', borderRadius: 10, padding: 4, border: '1px solid var(--line)' }}
      fill="var(--ink)"
    >
      {cells}
    </svg>
  )
}
