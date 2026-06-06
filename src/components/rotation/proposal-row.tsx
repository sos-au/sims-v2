'use client'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Pencil, Star } from 'lucide-react'

export type ProposalAction = 'KEEP' | 'ROTATE' | 'DISCONTINUE' | 'NEW' | 'REMOVE_FROM_WAITLIST'

export interface Proposal {
  id: string
  serialNo: number
  sevadarName: string
  gender: 'M' | 'F'
  currentArea: string
  currentAreaStartDate: string
  action: ProposalAction
  proposedArea: string
  leadFeedback: number // 1–5
  wednesdayAvailable: boolean
  comments: string
}

const actionBadgeClass: Record<ProposalAction, string> = {
  KEEP: 'bg-blue-100 text-blue-800 border-blue-200',
  ROTATE: 'bg-amber-100 text-amber-800 border-amber-200',
  DISCONTINUE: 'bg-red-100 text-red-800 border-red-200',
  NEW: 'bg-green-100 text-green-800 border-green-200',
  REMOVE_FROM_WAITLIST: 'bg-red-100 text-red-800 border-red-200',
}

const actionLabel: Record<ProposalAction, string> = {
  KEEP: 'Keep',
  ROTATE: 'Rotate',
  DISCONTINUE: 'Discontinue',
  NEW: 'New',
  REMOVE_FROM_WAITLIST: 'Remove',
}

function StarRating({ rating }: { rating: number }) {
  return (
    <div className="flex gap-0.5">
      {[1, 2, 3, 4, 5].map((n) => (
        <Star
          key={n}
          className={`h-3.5 w-3.5 ${n <= rating ? 'fill-amber-400 text-amber-400' : 'text-slate-200'}`}
        />
      ))}
    </div>
  )
}

interface ProposalRowProps {
  proposal: Proposal
  onEdit: (id: string) => void
}

export function ProposalRow({ proposal, onEdit }: ProposalRowProps) {
  return (
    <tr className="border-b border-slate-100 hover:bg-slate-50 text-sm">
      <td className="py-3 px-4 text-slate-500 tabular-nums">{proposal.serialNo}</td>
      <td className="py-3 px-4 font-medium text-slate-900">{proposal.sevadarName}</td>
      <td className="py-3 px-4 text-slate-600">{proposal.gender}</td>
      <td className="py-3 px-4 text-slate-600">{proposal.currentArea}</td>
      <td className="py-3 px-4 text-slate-500 text-xs">{proposal.currentAreaStartDate}</td>
      <td className="py-3 px-4">
        <span
          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium ${actionBadgeClass[proposal.action]}`}
        >
          {actionLabel[proposal.action]}
        </span>
      </td>
      <td className="py-3 px-4 text-slate-600">{proposal.proposedArea || '—'}</td>
      <td className="py-3 px-4">
        <StarRating rating={proposal.leadFeedback} />
      </td>
      <td className="py-3 px-4 text-center">
        <Badge variant={proposal.wednesdayAvailable ? 'default' : 'outline'} className="text-xs">
          {proposal.wednesdayAvailable ? 'Yes' : 'No'}
        </Badge>
      </td>
      <td className="py-3 px-4 text-slate-500 text-xs max-w-[160px] truncate">{proposal.comments || '—'}</td>
      <td className="py-3 px-4">
        <Button
          variant="ghost"
          size="sm"
          onClick={() => onEdit(proposal.id)}
          className="h-7 w-7 p-0"
        >
          <Pencil className="h-3.5 w-3.5" />
        </Button>
      </td>
    </tr>
  )
}
