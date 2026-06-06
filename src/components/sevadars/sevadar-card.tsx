import Link from 'next/link'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { User, MapPin } from 'lucide-react'

export interface Sevadar {
  id: string
  name: string
  gender: 'M' | 'F'
  currentArea: string | null
  status: 'ACTIVE' | 'INACTIVE' | 'WAITLIST'
  centreName: string
}

const statusVariant: Record<Sevadar['status'], 'default' | 'secondary' | 'outline'> = {
  ACTIVE: 'default',
  INACTIVE: 'secondary',
  WAITLIST: 'outline',
}

interface SevadarCardProps {
  sevadar: Sevadar
}

export function SevadarCard({ sevadar }: SevadarCardProps) {
  return (
    <Link href={`/dashboard/sevadars/${sevadar.id}`}>
      <Card className="hover:shadow-md transition-shadow cursor-pointer">
        <CardHeader className="pb-2">
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-slate-100">
                <User className="h-4 w-4 text-slate-500" />
              </div>
              <div>
                <p className="font-medium text-sm text-slate-900">{sevadar.name}</p>
                <p className="text-xs text-slate-500">{sevadar.gender === 'M' ? 'Male' : 'Female'}</p>
              </div>
            </div>
            <Badge variant={statusVariant[sevadar.status]} className="text-xs">
              {sevadar.status}
            </Badge>
          </div>
        </CardHeader>
        <CardContent>
          {sevadar.currentArea ? (
            <span className="flex items-center gap-1 text-xs text-slate-500">
              <MapPin className="h-3 w-3" />
              {sevadar.currentArea}
            </span>
          ) : (
            <span className="text-xs text-slate-400 italic">No area assigned</span>
          )}
        </CardContent>
      </Card>
    </Link>
  )
}
