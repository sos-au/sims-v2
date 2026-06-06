'use client'

/**
 * Sangat — the wider community: all members (sevadars are a subset), with a
 * Members table and a Households (families) view. Wired to the live backend,
 * centre-scoped via the centre switcher.
 */
import * as React from 'react'
import { useRouter } from 'next/navigation'
import { Icon } from '@/components/icon'
import { Avatar, Badge, GenderTag, fullName } from '@/components/primitives'
import { useCentre } from '@/components/centre-context'
import { useFamilies, useMembers, type MemberFilter } from '@/lib/sangat-api'

function fmtPhone(p?: string | null) {
  if (!p) return '—'
  const d = p.replace(/\s/g, '')
  if (/^04\d{8}$/.test(d)) return d.slice(0, 4) + ' ' + d.slice(4, 7) + ' ' + d.slice(7)
  return p
}

type View = 'members' | 'households'
const PAGE_SIZE = 50

export default function SangatPage() {
  const { centreId, centre } = useCentre()
  const router = useRouter()
  const [view, setView] = React.useState<View>('members')
  const [search, setSearch] = React.useState('')
  const [filter, setFilter] = React.useState<MemberFilter>('all')
  const [page, setPage] = React.useState(0)

  React.useEffect(() => setPage(0), [search, filter, centreId])

  const { data: members, isLoading: membersLoading, isFetching: membersFetching } = useMembers({
    centreId,
    search,
    filter,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  })
  const { data: families } = useFamilies({ centreId })

  const total = members?.total ?? 0
  const rangeStart = total === 0 ? 0 : page * PAGE_SIZE + 1
  const rangeEnd = Math.min(total, (page + 1) * PAGE_SIZE)

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name} Centre</div>
          <h1 className="title">Sangat</h1>
          <p className="subtitle">
            The wider community. Sevadars are a subset; members belong to households.
          </p>
        </div>
      </div>

      {/* stat strip */}
      <div className="row" style={{ gap: 14, marginBottom: 20, flexWrap: 'wrap' }}>
        <Stat label="Members" value={total ? total.toLocaleString() : '—'} />
        <Stat label="Households" value={families?.length ?? '—'} />
      </div>

      {/* toolbar */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="row" style={{ justifyContent: 'space-between', gap: 14, flexWrap: 'wrap' }}>
          <div className="seg">
            <button className={view === 'members' ? 'on' : ''} onClick={() => setView('members')}>
              Members
            </button>
            <button className={view === 'households' ? 'on' : ''} onClick={() => setView('households')}>
              Households
            </button>
          </div>
          <div className="searchbar" style={{ maxWidth: 320 }}>
            <Icon name="search" />
            <input
              placeholder="Search by name…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
        {view === 'members' && (
          <div className="row" style={{ gap: 8, marginTop: 14, flexWrap: 'wrap' }}>
            {(
              [
                ['all', 'All'],
                ['sevadars', 'Sevadars'],
                ['non_sevadars', 'Members'],
              ] as [MemberFilter, string][]
            ).map(([k, label]) => (
              <button
                key={k}
                className={'chip' + (filter === k ? ' on' : '')}
                onClick={() => setFilter(k)}
              >
                {label}
              </button>
            ))}
            <span className="faint" style={{ fontSize: 12.5, marginLeft: 'auto', alignSelf: 'center' }}>
              {members?.total ?? 0} members
            </span>
          </div>
        )}
      </div>

      {view === 'members' ? (
        <>
        <div className="card" style={{ overflow: 'hidden' }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Member</th>
                <th>Household</th>
                <th>Seva status</th>
                <th>Suburb</th>
                <th>Phone</th>
              </tr>
            </thead>
            <tbody>
              {membersLoading && (
                <tr>
                  <td colSpan={5} style={{ textAlign: 'center', padding: 32, cursor: 'default' }}>
                    <span className="faint">Loading members…</span>
                  </td>
                </tr>
              )}
              {!membersLoading && (members?.items.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={5} style={{ textAlign: 'center', padding: 32, cursor: 'default' }}>
                    <span className="faint">No members match these filters.</span>
                  </td>
                </tr>
              )}
              {members?.items.map((m) => {
                const name = fullName(m.first_name, m.last_name)
                return (
                  <tr key={m.id} onClick={() => router.push(`/sangat/${m.id}`)}>
                    <td>
                      <div className="row" style={{ gap: 11 }}>
                        <Avatar name={name} size={36} />
                        <div style={{ minWidth: 0 }}>
                          <div className="row" style={{ gap: 7 }}>
                            <span style={{ fontWeight: 700, color: 'var(--ink)' }}>{name}</span>
                            <GenderTag g={m.gender} />
                          </div>
                          <div className="faint" style={{ fontSize: 12 }}>
                            {m.age ? `${m.age} yrs` : m.id.slice(0, 8)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td>
                      {m.family_label ? (
                        <span style={{ color: 'var(--ink-soft)' }}>{m.family_label}</span>
                      ) : (
                        <span className="faint">—</span>
                      )}
                    </td>
                    <td>
                      {m.is_sevadar ? (
                        <Badge kind="indigo">
                          Sevadar{m.seva_area ? ` · ${m.seva_area.split(' · ').pop()}` : ''}
                        </Badge>
                      ) : (
                        <Badge kind="gray">Member</Badge>
                      )}
                    </td>
                    <td>{m.suburb ?? <span className="faint">—</span>}</td>
                    <td>
                      <span className="row" style={{ gap: 7, fontSize: 13, color: 'var(--ink-soft)' }}>
                        <Icon name="phone" style={{ width: 14, height: 14, color: 'var(--ink-faint)' }} />
                        {fmtPhone(m.mobile)}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {total > PAGE_SIZE && (
          <div className="row" style={{ justifyContent: 'space-between', marginTop: 16 }}>
            <span className="muted" style={{ fontSize: 13 }}>
              Showing <b className="tnum">{rangeStart.toLocaleString()}</b>–
              <b className="tnum">{rangeEnd.toLocaleString()}</b> of{' '}
              <b className="tnum">{total.toLocaleString()}</b>
              {membersFetching && <span className="faint"> · loading…</span>}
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
        </>
      ) : (
        <Households families={families} />
      )}
    </div>
  )
}

function Households({ families }: { families: import('@/lib/api-types').FamilyItem[] | undefined }) {
  if (!families || families.length === 0) {
    return (
      <div className="empty card card-pad" style={{ padding: '50px 30px' }}>
        <span className="faint">No households recorded for this centre.</span>
      </div>
    )
  }
  return (
    <div
      style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(330px, 1fr))', gap: 14 }}
    >
      {families.map((f) => {
        const surname = f.members.find((m) => m.last_name)?.last_name ?? 'Family'
        return (
          <div key={f.id} className="card card-pad">
            <div className="row" style={{ gap: 12, marginBottom: 12 }}>
              <Avatar name={surname} size={40} square />
              <div className="grow" style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 800, fontSize: 14.5, color: 'var(--ink)' }}>
                  {surname} family
                </div>
                <div className="faint" style={{ fontSize: 12 }}>
                  {f.member_count} member{f.member_count === 1 ? '' : 's'}
                  {f.suburb ? ` · ${f.suburb}` : ''}
                </div>
              </div>
              {f.sevadar_count > 0 && (
                <Badge kind="indigo">
                  {f.sevadar_count} sevadar{f.sevadar_count === 1 ? '' : 's'}
                </Badge>
              )}
            </div>
            <div className="col" style={{ gap: 6 }}>
              {f.members.map((m) => (
                <div
                  key={m.id}
                  className="row"
                  style={{ gap: 9, padding: '6px 0', borderTop: '1px solid var(--line-soft)' }}
                >
                  <Avatar name={fullName(m.first_name, m.last_name)} size={24} />
                  <span style={{ fontSize: 13, color: 'var(--ink-soft)', fontWeight: 600 }}>
                    {fullName(m.first_name, m.last_name)}
                  </span>
                  {m.is_sevadar && (
                    <span style={{ marginLeft: 'auto' }}>
                      <Badge kind="gray">Sevadar</Badge>
                    </span>
                  )}
                </div>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="card card-pad" style={{ flex: 1, minWidth: 180 }}>
      <div className="muted" style={{ fontSize: 13, fontWeight: 600 }}>
        {label}
      </div>
      <div className="stat-num" style={{ marginTop: 6 }}>
        {value}
      </div>
    </div>
  )
}
