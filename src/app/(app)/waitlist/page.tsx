'use client'

/**
 * Waitlist — faithful port of screen-waitlist.jsx, wired to the live /waitlist
 * API (centre-scoped, ordered by queue position). Per the no-drawers rule the
 * prototype's slide-over detail is replaced with a centered Dialog.
 */
import * as React from 'react'
import { Icon } from '@/components/icon'
import { Avatar, Badge, GenderTag, fullName } from '@/components/primitives'
import { useCentre } from '@/components/centre-context'
import { useWaitlist } from '@/lib/people-api'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import type { WaitlistEntry } from '@/lib/api-types'

const statusKind: Record<string, 'ok' | 'warn' | 'indigo' | 'gray'> = {
  WAITING: 'indigo',
  CONTACTED: 'ok',
  AWAITING_CALLBACK: 'warn',
  READY: 'ok',
}

function statusLabel(s: string) {
  return s
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/^\w/, (c) => c.toUpperCase())
}

// "[5 contact attempt(s)] ..." -> 5
function attemptCount(notes: string | null): number {
  const m = (notes ?? '').match(/\[(\d+)\s+contact attempt/)
  return m ? Number(m[1]) : 0
}

export default function WaitlistPage() {
  const { centre, centreId } = useCentre()
  const { data: list = [], isLoading } = useWaitlist(centreId)
  const [open, setOpen] = React.useState<WaitlistEntry | null>(null)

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
        <div className="row" style={{ gap: 10 }}>
          <button className="btn btn-ghost">
            <Icon name="download" /> Export
          </button>
          <button className="btn btn-primary">
            <Icon name="plus" /> Add to waitlist
          </button>
        </div>
      </div>

      <div className="card" style={{ overflow: 'hidden' }}>
        <table className="tbl">
          <thead>
            <tr>
              <th style={{ width: 56 }}>#</th>
              <th>Member</th>
              <th>Wednesday</th>
              <th>Transport</th>
              <th>Status</th>
              <th style={{ textAlign: 'center' }}>Contact</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} style={{ textAlign: 'center', padding: 32, cursor: 'default' }}>
                  <span className="faint">Loading waitlist…</span>
                </td>
              </tr>
            )}
            {list.map((w) => {
              const name = fullName(w.first_name, w.last_name)
              const tries = attemptCount(w.notes)
              return (
                <tr key={w.id} onClick={() => setOpen(w)}>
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
                    <span style={{ fontSize: 13 }}>{w.transport_mode ?? '—'}</span>
                  </td>
                  <td>
                    <Badge kind={statusKind[w.status] ?? 'gray'}>{statusLabel(w.status)}</Badge>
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
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <Dialog open={!!open} onOpenChange={(v) => !v && setOpen(null)}>
        <DialogContent
          showCloseButton={false}
          className="p-0 sm:max-w-[540px] overflow-hidden gap-0"
        >
          {open && <WaitDetail w={open} onClose={() => setOpen(null)} />}
        </DialogContent>
      </Dialog>
    </div>
  )
}

function WaitDetail({ w, onClose }: { w: WaitlistEntry; onClose: () => void }) {
  const name = fullName(w.first_name, w.last_name)
  return (
    <>
      <div style={{ background: 'oklch(0.32 0.035 274)', color: 'white', padding: '20px 26px', flexShrink: 0 }}>
        <div className="row" style={{ justifyContent: 'space-between', marginBottom: 14 }}>
          <span style={{ fontSize: 12.5, color: 'oklch(0.78 0.03 274)', fontWeight: 600 }}>
            Waitlist position #{w.position ?? '—'}
          </span>
          <button className="icon-btn" style={{ color: 'oklch(0.85 0.02 274)' }} onClick={onClose}>
            <Icon name="x" />
          </button>
        </div>
        <div className="row" style={{ gap: 14 }}>
          <Avatar name={name} size={54} square />
          <div className="grow" style={{ flex: 1 }}>
            <div className="row" style={{ gap: 9 }}>
              <h2 style={{ fontSize: 20, fontWeight: 800, margin: 0 }}>{name}</h2>
              <GenderTag g={w.gender} />
            </div>
            <div style={{ fontSize: 13, color: 'oklch(0.82 0.02 274)', marginTop: 4 }}>
              Sangat member ·{' '}
              {w.original_waitlisted_at
                ? 'added ' +
                  new Date(w.original_waitlisted_at).toLocaleDateString('en-AU', {
                    day: 'numeric',
                    month: 'long',
                  })
                : '—'}
            </div>
          </div>
          <Badge kind={statusKind[w.status] ?? 'gray'}>{statusLabel(w.status)}</Badge>
        </div>
      </div>

      <div style={{ padding: '22px 26px 26px' }}>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 22 }}>
          <KV label="Wednesday available" value={w.wednesday_available ? 'Yes' : 'No'} good={!!w.wednesday_available} />
          <KV label="Transport" value={w.transport_mode ?? '—'} />
          <KV label="Available now" value={w.is_available ? 'Yes' : 'No'} good={!!w.is_available} />
          <KV label="Contact attempts" value={String(attemptCount(w.notes))} />
        </div>

        {w.notes && (
          <div className="card card-pad" style={{ padding: '13px 15px', background: 'var(--surface-2)' }}>
            <div className="faint" style={{ fontSize: 11.5, fontWeight: 700, marginBottom: 6 }}>
              NOTES
            </div>
            <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.55, color: 'var(--ink-soft)' }}>
              {w.notes}
            </p>
          </div>
        )}
      </div>

      <div
        className="row"
        style={{ gap: 10, padding: '14px 26px', borderTop: '1px solid var(--line)', background: 'var(--surface)' }}
      >
        <button className="btn btn-ghost grow" style={{ flex: 1 }} onClick={onClose}>
          Close
        </button>
        <button className="btn btn-primary grow" style={{ flex: 1 }}>
          <Icon name="arrowRight" /> Bring into rotation
        </button>
      </div>
    </>
  )
}

function KV({ label, value, good }: { label: string; value: string; good?: boolean }) {
  return (
    <div className="card card-pad" style={{ padding: '11px 14px' }}>
      <div className="faint" style={{ fontSize: 11.5, fontWeight: 700, textTransform: 'uppercase' }}>
        {label}
      </div>
      <div className="row" style={{ gap: 6, marginTop: 4 }}>
        {good !== undefined && (
          <span
            className="badge-dot"
            style={{ background: good ? 'var(--ok)' : 'var(--ink-faint)', width: 8, height: 8 }}
          />
        )}
        <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--ink)' }}>{value}</span>
      </div>
    </div>
  )
}
