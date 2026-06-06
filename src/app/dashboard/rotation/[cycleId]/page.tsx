'use client'

import { useState } from 'react'
import { PageHeader } from '@/components/common/page-header'
import { ProposalRow, type Proposal, type ProposalAction } from '@/components/rotation/proposal-row'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Search, CheckCircle } from 'lucide-react'

// Placeholder proposals — replace with React Query fetch
const PLACEHOLDER_PROPOSALS: Proposal[] = [
  {
    id: 'p-1',
    serialNo: 1,
    sevadarName: 'Rajesh Kumar',
    gender: 'M',
    currentArea: 'Langar Hall',
    currentAreaStartDate: '01 Jan 2025',
    action: 'KEEP',
    proposedArea: 'Langar Hall',
    leadFeedback: 4,
    wednesdayAvailable: true,
    comments: 'Reliable and punctual',
  },
  {
    id: 'p-2',
    serialNo: 2,
    sevadarName: 'Priya Sharma',
    gender: 'F',
    currentArea: 'Registration',
    currentAreaStartDate: '01 Apr 2024',
    action: 'ROTATE',
    proposedArea: 'Info Desk',
    leadFeedback: 3,
    wednesdayAvailable: false,
    comments: '',
  },
  {
    id: 'p-3',
    serialNo: 3,
    sevadarName: 'Amit Singh',
    gender: 'M',
    currentArea: 'Parking',
    currentAreaStartDate: '01 Jul 2024',
    action: 'DISCONTINUE',
    proposedArea: '',
    leadFeedback: 2,
    wednesdayAvailable: true,
    comments: 'Frequently absent',
  },
  {
    id: 'p-4',
    serialNo: 4,
    sevadarName: 'Meena Patel',
    gender: 'F',
    currentArea: '',
    currentAreaStartDate: '',
    action: 'NEW',
    proposedArea: 'Langar Hall',
    leadFeedback: 5,
    wednesdayAvailable: true,
    comments: 'Joining from waitlist',
  },
  {
    id: 'p-5',
    serialNo: 5,
    sevadarName: 'Suresh Verma',
    gender: 'M',
    currentArea: 'Gate Duty',
    currentAreaStartDate: '01 Jan 2025',
    action: 'KEEP',
    proposedArea: 'Gate Duty',
    leadFeedback: 4,
    wednesdayAvailable: false,
    comments: '',
  },
]

const ALL_ACTIONS: ProposalAction[] = ['KEEP', 'ROTATE', 'DISCONTINUE', 'NEW', 'REMOVE_FROM_WAITLIST']
const ACTION_LABELS: Record<ProposalAction, string> = {
  KEEP: 'Keep',
  ROTATE: 'Rotate',
  DISCONTINUE: 'Discontinue',
  NEW: 'New',
  REMOVE_FROM_WAITLIST: 'Remove from Waitlist',
}

interface PageProps {
  params: Promise<{ cycleId: string }>
}

export default function RotationBoardPage({ params: _params }: PageProps) {
  const [search, setSearch] = useState('')
  const [actionFilter, setActionFilter] = useState<string>('ALL')
  const [areaFilter, setAreaFilter] = useState<string>('ALL')

  // Unique areas for filter
  const areas = Array.from(
    new Set(PLACEHOLDER_PROPOSALS.map((p) => p.currentArea).filter(Boolean))
  )

  const filtered = PLACEHOLDER_PROPOSALS.filter((p) => {
    const matchesSearch = p.sevadarName.toLowerCase().includes(search.toLowerCase())
    const matchesAction = actionFilter === 'ALL' || p.action === (actionFilter as ProposalAction)
    const matchesArea = areaFilter === 'ALL' || p.currentArea === areaFilter
    return matchesSearch && matchesAction && matchesArea
  })

  // Stats
  const stats = ALL_ACTIONS.map((action) => ({
    action,
    count: PLACEHOLDER_PROPOSALS.filter((p) => p.action === action).length,
  })).filter((s) => s.count > 0)

  const handleEdit = (id: string) => {
    // TODO: open edit dialog
    console.log('Edit proposal', id)
  }

  return (
    <div className="space-y-5">
      {/* Page header */}
      <PageHeader
        title="Q3 2025 Rotation"
        description="Sydney Centre"
        action={
          <div className="flex items-center gap-3">
            <Badge variant="secondary" className="text-sm px-3 py-1">In Review</Badge>
            <Button className="gap-2 bg-brand-navy hover:bg-brand-navy/90">
              <CheckCircle className="h-4 w-4" />
              Confirm Cycle
            </Button>
          </div>
        }
      />

      {/* Stats bar */}
      <div className="flex flex-wrap gap-3">
        <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
          <span className="font-medium text-slate-700">Total:</span>
          <span className="text-slate-900 font-semibold">{PLACEHOLDER_PROPOSALS.length}</span>
        </div>
        {stats.map((s) => (
          <div
            key={s.action}
            className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
          >
            <span className="font-medium text-slate-500">{ACTION_LABELS[s.action]}:</span>
            <span className="font-semibold text-slate-900">{s.count}</span>
          </div>
        ))}
      </div>

      {/* Filter bar */}
      <div className="flex flex-wrap gap-3 rounded-lg border border-slate-200 bg-white p-3">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
          <Input
            placeholder="Search by name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-8"
          />
        </div>

        <Select
          value={actionFilter}
          onValueChange={(v) => setActionFilter(v ?? 'ALL')}
        >
          <SelectTrigger className="w-44">
            <SelectValue placeholder="Filter by action" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">All Actions</SelectItem>
            {ALL_ACTIONS.map((a) => (
              <SelectItem key={a} value={a}>
                {ACTION_LABELS[a]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select value={areaFilter} onValueChange={(v) => setAreaFilter(v ?? 'ALL')}>
          <SelectTrigger className="w-44">
            <SelectValue placeholder="Filter by area" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">All Areas</SelectItem>
            {areas.map((area) => (
              <SelectItem key={area} value={area}>
                {area}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Proposals table */}
      <div className="rounded-lg border border-slate-200 bg-white overflow-x-auto">
        <table className="w-full min-w-[900px]">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-left">
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">S.No.</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Name</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Gender</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Current Area</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Area Since</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Action</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Proposed Area</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Lead Feedback</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide text-center">Wed</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide">Comments</th>
              <th className="py-3 px-4 text-xs font-semibold text-slate-500 uppercase tracking-wide"></th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={11} className="py-12 text-center text-slate-400 text-sm">
                  No proposals match your filters.
                </td>
              </tr>
            ) : (
              filtered.map((proposal) => (
                <ProposalRow key={proposal.id} proposal={proposal} onEdit={handleEdit} />
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
