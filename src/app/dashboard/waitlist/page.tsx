import { PageHeader } from '@/components/common/page-header'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { UserPlus, Clock } from 'lucide-react'

interface WaitlistEntry {
  id: string
  name: string
  gender: 'M' | 'F'
  appliedDate: string
  preferredArea: string | null
  notes: string
}

const PLACEHOLDER_WAITLIST: WaitlistEntry[] = [
  {
    id: 'w-1',
    name: 'Deepak Nair',
    gender: 'M',
    appliedDate: '01 Mar 2025',
    preferredArea: 'Langar Hall',
    notes: 'Available weekends',
  },
  {
    id: 'w-2',
    name: 'Sunita Bose',
    gender: 'F',
    appliedDate: '15 Mar 2025',
    preferredArea: null,
    notes: '',
  },
  {
    id: 'w-3',
    name: 'Vijay Mehta',
    gender: 'M',
    appliedDate: '01 Apr 2025',
    preferredArea: 'Gate Duty',
    notes: 'Has prior seva experience',
  },
]

export default function WaitlistPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Waitlist"
        description="Sevadars waiting to be assigned to a seva area"
        action={
          <Button className="gap-2">
            <UserPlus className="h-4 w-4" />
            Add to Waitlist
          </Button>
        }
      />

      <div className="space-y-3">
        {PLACEHOLDER_WAITLIST.map((entry, idx) => (
          <Card key={entry.id}>
            <CardContent className="flex items-center justify-between py-4">
              <div className="flex items-center gap-4">
                <span className="text-slate-400 text-sm tabular-nums w-6">{idx + 1}.</span>
                <div>
                  <p className="font-medium text-slate-900 text-sm">{entry.name}</p>
                  <p className="text-xs text-slate-500">
                    {entry.gender === 'M' ? 'Male' : 'Female'}
                    {entry.preferredArea && ` · Prefers: ${entry.preferredArea}`}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-3">
                {entry.notes && (
                  <span className="text-xs text-slate-500 max-w-[200px] truncate hidden sm:block">
                    {entry.notes}
                  </span>
                )}
                <span className="flex items-center gap-1 text-xs text-slate-400">
                  <Clock className="h-3 w-3" />
                  {entry.appliedDate}
                </span>
                <Badge variant="outline" className="text-xs">Waiting</Badge>
                <Button variant="outline" size="sm" className="text-xs">Assign</Button>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  )
}
