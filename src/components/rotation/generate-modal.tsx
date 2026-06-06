'use client'

/**
 * Generate feedback forms — Dialog listing each Satsang area with a generate
 * button + "generate all". Faithful port of the prototype's GenerateModal.
 * Area names come from the live seva-area tree.
 */
import * as React from 'react'
import { Icon } from '@/components/icon'
import { Dialog, DialogContent } from '@/components/ui/dialog'

export function GenerateModal({
  open,
  onOpenChange,
  areas,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  areas: string[]
}) {
  const [done, setDone] = React.useState<Record<string, boolean>>({})

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent showCloseButton={false} className="p-0 sm:max-w-[560px] overflow-hidden gap-0">
        <div className="card-pad" style={{ borderBottom: '1px solid var(--line)' }}>
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <div>
              <h2 className="sec" style={{ fontSize: 17 }}>
                Generate lead feedback forms
              </h2>
              <div className="sec-sub" style={{ marginTop: 3 }}>
                One pre-filled Excel form per Satsang area
              </div>
            </div>
            <button className="icon-btn" onClick={() => onOpenChange(false)}>
              <Icon name="x" />
            </button>
          </div>
        </div>
        <div className="card-pad" style={{ maxHeight: '60vh', overflowY: 'auto' }}>
          <p className="muted" style={{ fontSize: 13.5, margin: '0 0 14px', lineHeight: 1.55 }}>
            Each form is pre-filled with the area&apos;s current sevadars and the six rating criteria.
            Download and send to the relevant team lead.
          </p>
          <div className="col" style={{ gap: 8 }}>
            {areas.map((a) => (
              <div
                key={a}
                className="row"
                style={{ gap: 12, padding: '11px 14px', border: '1px solid var(--line)', borderRadius: 10, background: 'var(--surface-2)' }}
              >
                <span
                  style={{ width: 34, height: 34, borderRadius: 9, background: 'oklch(0.95 0.04 158)', color: 'var(--ok)', display: 'grid', placeItems: 'center' }}
                >
                  <Icon name="reports" />
                </span>
                <div className="grow" style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: 13.5 }}>{a}</div>
                  <div className="faint" style={{ fontSize: 12 }}>
                    Feedback_{a.replace(/[^a-z]/gi, '')}_2026.xlsx
                  </div>
                </div>
                <button
                  className={'btn btn-sm ' + (done[a] ? 'btn-soft' : 'btn-ghost')}
                  onClick={() => setDone((d) => ({ ...d, [a]: true }))}
                >
                  {done[a] ? (
                    <>
                      <Icon name="check" /> Generated
                    </>
                  ) : (
                    <>
                      <Icon name="download" /> Generate
                    </>
                  )}
                </button>
              </div>
            ))}
          </div>
        </div>
        <div className="card-pad" style={{ borderTop: '1px solid var(--line)' }}>
          <button
            className="btn btn-primary"
            style={{ width: '100%' }}
            onClick={() => {
              const all: Record<string, boolean> = {}
              areas.forEach((a) => (all[a] = true))
              setDone(all)
            }}
          >
            <Icon name="download" /> Generate all {areas.length} forms
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
