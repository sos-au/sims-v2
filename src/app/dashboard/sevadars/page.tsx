import { PageHeader } from '@/components/common/page-header'
import { SevadarCard, type Sevadar } from '@/components/sevadars/sevadar-card'
import { Button } from '@/components/ui/button'
import { UserPlus } from 'lucide-react'

const PLACEHOLDER_SEVADARS: Sevadar[] = [
  { id: 's-1', name: 'Rajesh Kumar', gender: 'M', currentArea: 'Langar Hall', status: 'ACTIVE', centreName: 'Sydney Centre' },
  { id: 's-2', name: 'Priya Sharma', gender: 'F', currentArea: 'Registration', status: 'ACTIVE', centreName: 'Sydney Centre' },
  { id: 's-3', name: 'Amit Singh', gender: 'M', currentArea: 'Parking', status: 'INACTIVE', centreName: 'Sydney Centre' },
  { id: 's-4', name: 'Meena Patel', gender: 'F', currentArea: null, status: 'WAITLIST', centreName: 'Sydney Centre' },
  { id: 's-5', name: 'Suresh Verma', gender: 'M', currentArea: 'Gate Duty', status: 'ACTIVE', centreName: 'Sydney Centre' },
  { id: 's-6', name: 'Anita Gupta', gender: 'F', currentArea: 'Langar Hall', status: 'ACTIVE', centreName: 'Sydney Centre' },
]

export default function SevadarsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Sevadars"
        description="All sevadars registered at this centre"
        action={
          <Button className="gap-2">
            <UserPlus className="h-4 w-4" />
            Add Sevadar
          </Button>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {PLACEHOLDER_SEVADARS.map((s) => (
          <SevadarCard key={s.id} sevadar={s} />
        ))}
      </div>
    </div>
  )
}
