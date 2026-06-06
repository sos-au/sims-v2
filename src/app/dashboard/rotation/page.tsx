import { PageHeader } from '@/components/common/page-header'
import { CycleCard, type RotationCycle } from '@/components/rotation/cycle-card'
import { Button } from '@/components/ui/button'
import { Plus } from 'lucide-react'

// Placeholder data — replace with React Query fetch
const PLACEHOLDER_CYCLES: RotationCycle[] = [
  {
    id: 'cycle-1',
    name: 'Q3 2025 Rotation',
    centreName: 'Sydney Centre',
    status: 'IN_REVIEW',
    startDate: '1 Jul 2025',
    endDate: '30 Sep 2025',
    sevadarCount: 42,
  },
  {
    id: 'cycle-2',
    name: 'Q2 2025 Rotation',
    centreName: 'Sydney Centre',
    status: 'ACTIVE',
    startDate: '1 Apr 2025',
    endDate: '30 Jun 2025',
    sevadarCount: 38,
  },
  {
    id: 'cycle-3',
    name: 'Q1 2025 Rotation',
    centreName: 'Sydney Centre',
    status: 'CLOSED',
    startDate: '1 Jan 2025',
    endDate: '31 Mar 2025',
    sevadarCount: 35,
  },
]

export default function RotationPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Rotation Cycles"
        description="Manage sevadar rotation planning across all centres"
        action={
          <Button className="gap-2">
            <Plus className="h-4 w-4" />
            New Cycle
          </Button>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {PLACEHOLDER_CYCLES.map((cycle) => (
          <CycleCard key={cycle.id} cycle={cycle} />
        ))}
      </div>
    </div>
  )
}
