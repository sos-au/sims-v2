'use client'

/**
 * Waitlist — sangat members waiting to be brought into active seva, ordered by
 * queue position. Clicking a row opens that entry's dedicated waitlist detail
 * page (member/waitlist summary, assigned caller, contact log).
 */
import * as React from 'react'
import { useRouter } from 'next/navigation'
import { Icon } from '@/components/icon'
import { Avatar, Badge, GenderTag, fullName } from '@/components/primitives'
import { useCentre } from '@/components/centre-context'
import { Pagination } from '@/components/pagination'
import { useWaitlist } from '@/lib/people-api'

const PAGE_SIZE = 50

export default function WaitlistPage() {
  const { centre, centreId } = useCentre()
  const router = useRouter()
  const [page, setPage] = React.useState(0)
  React.useEffect(() => setPage(0), [centreId])
  const { data, isLoading, isFetching } = useWaitlist({
    centreId,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  })
  const list = data?.items ?? []
  const total = data?.total ?? 0

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? '…'} · Waitlist</div>
          <h1 className="title">Seva waitlist</h1>
          <p className="subtitle">
            Sangat members waiting to be brought into active seva — ordered by queue position.
            Members need not be sevadars yet.
          </p>
        </div>
      </div>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginBottom: 12 }}
      />

      <div className="card" style={{ overflow: 'hidden' }}>
        <table className="tbl">
          <thead>
            <tr>
              <th style={{ width: 56 }}>#</th>
              <th>Member</th>
              <th>Wednesday</th>
              <th>Available now</th>
              <th>Transport</th>
              <th>Caller</th>
              <th style={{ textAlign: 'center' }}>Contact</th>
              <th style={{ width: 40 }}></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={8} style={{ textAlign: 'center', padding: 32, cursor: 'default' }}>
                  <span className="faint">Loading waitlist…</span>
                </td>
              </tr>
            )}
            {!isLoading && list.length === 0 && (
              <tr>
                <td colSpan={8} style={{ textAlign: 'center', padding: 32, cursor: 'default' }}>
                  <span className="faint">No one on the waitlist for this centre.</span>
                </td>
              </tr>
            )}
            {list.map((w) => {
              const name = fullName(w.first_name, w.last_name)
              const tries = w.contact_count
              return (
                <tr key={w.id} onClick={() => router.push(`/waitlist/${w.id}`)}>
                  <td>
                    <span
                      className="tnum"
                      style={{
                        display: 'grid',
                        placeItems: 'center',
                        width: 30,
                        height: 30,
                        borderRadius: 8,
                        background: 'var(--indigo-tint)',
                        color: 'var(--indigo-700)',
                        fontWeight: 800,
                        fontSize: 13,
                      }}
                    >
                      {w.position ?? '—'}
                    </span>
                  </td>
                  <td>
                    <div className="row" style={{ gap: 10 }}>
                      <Avatar name={name} size={32} />
                      <div>
                        <div className="row" style={{ gap: 6 }}>
                          <b style={{ color: 'var(--ink)' }}>{name}</b>
                          <GenderTag g={w.gender} />
                        </div>
                        <div className="faint" style={{ fontSize: 11.5 }}>
                          {w.original_waitlisted_at
                            ? 'Added ' +
                              new Date(w.original_waitlisted_at).toLocaleDateString('en-AU', {
                                day: 'numeric',
                                month: 'short',
                              })
                            : '—'}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td>
                    {w.wednesday_available ? (
                      <Badge kind="ok">
                        <Icon name="check" /> Yes
                      </Badge>
                    ) : (
                      <Badge kind="gray">No</Badge>
                    )}
                  </td>
                  <td>
                    {w.is_available === null ? (
                      <span className="faint" style={{ fontSize: 13 }}>
                        —
                      </span>
                    ) : w.is_available ? (
                      <Badge kind="ok">
                        <Icon name="check" /> Yes
                      </Badge>
                    ) : (
                      <Badge kind="gray">No</Badge>
                    )}
                  </td>
                  <td>
                    <span style={{ fontSize: 13 }}>{w.transport_mode ?? '—'}</span>
                  </td>
                  <td>
                    {w.assigned_caller ? (
                      <div className="row" style={{ gap: 8 }}>
                        <Avatar name={w.assigned_caller} size={24} />
                        <span style={{ fontSize: 13, color: 'var(--ink)' }}>{w.assigned_caller}</span>
                      </div>
                    ) : (
                      <span className="faint" style={{ fontSize: 12.5, fontStyle: 'italic' }}>
                        Unassigned
                      </span>
                    )}
                  </td>
                  <td style={{ textAlign: 'center' }}>
                    <span
                      className="tnum"
                      style={{ fontWeight: 700, color: tries === 0 ? 'var(--warn)' : 'var(--ink-soft)' }}
                    >
                      {tries}
                    </span>
                    <span className="faint" style={{ fontSize: 11 }}>
                      {' '}
                      tries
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

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginTop: 16 }}
      />
    </div>
  )
}
