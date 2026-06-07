'use client'

/**
 * Rotation planner — THE CENTREPIECE. Faithful port of screen-rotation.jsx,
 * wired to the live API. This page IS the planner for the active cycle of the
 * currently-selected centre (defaults to Melbourne, where the seeded ~249
 * Satsang proposals live).
 *
 * Board (kanban) is the default layout; Table and Split sit behind a real
 * segmented control. Moving a card optimistically updates the summary counts.
 * Clicking a card opens the feedback Dialog (no drawers).
 */
import * as React from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { Icon } from '@/components/icon'
import { useCentre } from '@/components/centre-context'
import { useRotationCycles, useProposals, useConfirmCycle } from '@/lib/rotation-api'
import { useAreaNames } from '@/lib/areas-api'
import { computeStats, SummaryBar } from '@/components/rotation/summary-bar'
import { Kanban, TableView, SplitView } from '@/components/rotation/board'
import { FeedbackPanel } from '@/components/rotation/feedback-dialog'
import { GenerateModal } from '@/components/rotation/generate-modal'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { toast } from 'sonner'
import type { RotationProposal } from '@/lib/api-types'

type Layout = 'kanban' | 'table' | 'split'

export default function RotationPage() {
  const { centre, centreId } = useCentre()
  const searchParams = useSearchParams()
  const requestedCycle = searchParams.get('cycle')
  const { data: cycles, isLoading: cyclesLoading } = useRotationCycles(centreId)
  const cycle =
    (requestedCycle ? cycles?.find((c) => c.id === requestedCycle) : null) ??
    cycles?.[0] ??
    null
  const cycleId = cycle?.id ?? null

  const { data: proposals = [], isLoading: propsLoading } = useProposals(cycleId)
  const areaNames = useAreaNames('Satsang')
  const confirmCycle = useConfirmCycle(cycleId ?? '')

  const [layout, setLayout] = React.useState<Layout>('kanban')
  const [area, setArea] = React.useState('All areas')
  const [openId, setOpenId] = React.useState<string | null>(null)
  const [genOpen, setGenOpen] = React.useState(false)

  const areas = ['All areas', ...areaNames]

  const view = React.useMemo(
    () =>
      proposals.filter(
        (p) =>
          area === 'All areas' ||
          p.proposed_area?.area === area ||
          p.current_area?.area === area,
      ),
    [proposals, area],
  )

  const finalised = proposals.filter((p) => p.status === 'CONFIRMED').length
  const total = proposals.length
  const stats = React.useMemo(() => computeStats(proposals), [proposals])
  const allFinalised = total > 0 && finalised === total

  // The open proposal is read live from the array so optimistic edits reflect.
  const openProposal: RotationProposal | null = openId
    ? proposals.find((p) => p.id === openId) ?? null
    : null

  const handleConfirm = () => {
    confirmCycle.mutate(undefined, {
      onSuccess: () => toast.success('Rotation cycle confirmed'),
      onError: (e: unknown) => {
        const msg =
          (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
          'Could not confirm cycle'
        toast.error(msg)
      },
    })
  }

  if (cyclesLoading) {
    return (
      <div className="page page-wide fade-in">
        <div className="empty card card-pad" style={{ padding: '70px 30px' }}>
          <span className="faint">Loading rotation cycle…</span>
        </div>
      </div>
    )
  }

  if (!cycle) {
    return (
      <div className="page page-wide fade-in">
        <div className="empty card card-pad" style={{ padding: '70px 30px' }}>
          <h1 className="title" style={{ marginBottom: 8 }}>
            No active rotation
          </h1>
          <p className="subtitle" style={{ margin: '0 auto 18px' }}>
            {centre?.name ?? 'This centre'} has no rotation cycle yet.
          </p>
          <Link className="btn btn-primary" href="/rotation/new">
            <Icon name="plus" /> New rotation
          </Link>
        </div>
      </div>
    )
  }

  return (
    <div className="page page-wide fade-in" style={{ paddingBottom: 40 }}>
      {/* header */}
      <div className="page-head" style={{ marginBottom: 18 }}>
        <div>
          <div className="eyebrow">
            {centre?.name} · Rotation cycle {cycle.id.slice(0, 8)}
          </div>
          <h1 className="title">Rotation planner · Satsang</h1>
          <p className="subtitle">
            {cycle.name}. Opened {fmtDate(cycle.opens_at)} · closes {fmtDate(cycle.target_close_at)}.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Link className="btn btn-ghost" href="/rotation/new">
            <Icon name="plus" /> New rotation
          </Link>
          <button className="btn btn-ghost" onClick={() => setGenOpen(true)}>
            <Icon name="download" /> Feedback forms
          </button>
          <button
            className="btn btn-primary"
            disabled={!allFinalised || confirmCycle.isPending}
            onClick={handleConfirm}
          >
            <Icon name="check" /> Confirm rotation
          </button>
        </div>
      </div>

      {/* summary bar */}
      <SummaryBar stats={stats} finalised={finalised} total={total} />

      {/* toolbar */}
      <div
        className="row"
        style={{ justifyContent: 'space-between', margin: '20px 0 14px', flexWrap: 'wrap', gap: 12 }}
      >
        <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          {areas.map((a) => (
            <button
              key={a}
              onClick={() => setArea(a)}
              className={'chip' + (area === a ? ' on' : '')}
            >
              {a}
            </button>
          ))}
        </div>
        <div className="seg">
          {(
            [
              ['kanban', 'grid', 'Board'],
              ['table', 'list', 'Table'],
              ['split', 'split', 'Split'],
            ] as const
          ).map(([k, ic, lbl]) => (
            <button key={k} className={layout === k ? 'on' : ''} onClick={() => setLayout(k)}>
              <span className="row" style={{ gap: 6 }}>
                <Icon name={ic} style={{ width: 14, height: 14 }} />
                {lbl}
              </span>
            </button>
          ))}
        </div>
      </div>

      {propsLoading && (
        <div className="empty card card-pad" style={{ padding: '50px 30px' }}>
          <span className="faint">Loading {cycle.total_proposals} proposals…</span>
        </div>
      )}

      {!propsLoading && cycleId && layout === 'kanban' && (
        <Kanban proposals={view} cycleId={cycleId} onOpen={(p) => setOpenId(p.id)} />
      )}
      {!propsLoading && cycleId && layout === 'table' && (
        <TableView proposals={view} cycleId={cycleId} onOpen={(p) => setOpenId(p.id)} />
      )}
      {!propsLoading && cycleId && layout === 'split' && (
        <SplitView
          proposals={view}
          cycleId={cycleId}
          onOpen={(p) => setOpenId(p.id)}
          areaNames={areaNames}
        />
      )}

      {/* feedback dialog (replaces the prototype's drawer) */}
      <Dialog open={!!openId} onOpenChange={(v) => !v && setOpenId(null)}>
        <DialogContent showCloseButton={false} className="p-0 sm:max-w-[560px] overflow-hidden gap-0">
          {openProposal && cycleId && (
            <FeedbackPanel p={openProposal} cycleId={cycleId} onClose={() => setOpenId(null)} />
          )}
        </DialogContent>
      </Dialog>

      <GenerateModal open={genOpen} onOpenChange={setGenOpen} areas={areaNames} />
    </div>
  )
}

function fmtDate(d: string | null): string {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
}
