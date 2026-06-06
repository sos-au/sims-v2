import Link from 'next/link'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Calendar, Users } from 'lucide-react'

export type CycleStatus = 'DRAFT' | 'IN_REVIEW' | 'CONFIRMED' | 'ACTIVE' | 'CLOSED'

export interface RotationCycle {
  id: string
  name: string
  centreName: string
  status: CycleStatus
  startDate: string
  endDate: string
  sevadarCount: number
}

const statusVariant: Record<CycleStatus, 'default' | 'secondary' | 'destructive' | 'outline'> = {
  DRAFT: 'outline',
  IN_REVIEW: 'secondary',
  CONFIRMED: 'default',
  ACTIVE: 'default',
  CLOSED: 'secondary',
}

const statusLabel: Record<CycleStatus, string> = {
  DRAFT: 'Draft',
  IN_REVIEW: 'In Review',
  CONFIRMED: 'Confirmed',
  ACTIVE: 'Active',
  CLOSED: 'Closed',
}

interface CycleCardProps {
  cycle: RotationCycle
}

export function CycleCard({ cycle }: CycleCardProps) {
  return (
    <Link href={`/dashboard/rotation/${cycle.id}`}>
      <Card className="hover:shadow-md transition-shadow cursor-pointer">
        <CardHeader className="pb-2">
          <div className="flex items-start justify-between">
            <CardTitle className="text-base leading-snug">{cycle.name}</CardTitle>
            <Badge variant={statusVariant[cycle.status]}>{statusLabel[cycle.status]}</Badge>
          </div>
          <p className="text-xs text-slate-500">{cycle.centreName}</p>
        </CardHeader>
        <CardContent className="flex gap-4 text-sm text-slate-600">
          <span className="flex items-center gap-1">
            <Calendar className="h-3.5 w-3.5" />
            {cycle.startDate} – {cycle.endDate}
          </span>
          <span className="flex items-center gap-1">
            <Users className="h-3.5 w-3.5" />
            {cycle.sevadarCount} sevadars
          </span>
        </CardContent>
      </Card>
    </Link>
  )
}
