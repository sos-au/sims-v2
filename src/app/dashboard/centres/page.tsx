import { PageHeader } from '@/components/common/page-header'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Building2, Plus, Users, MapPin } from 'lucide-react'

interface Centre {
  id: string
  name: string
  city: string
  country: string
  sevadarCount: number
  status: 'ACTIVE' | 'INACTIVE'
}

const PLACEHOLDER_CENTRES: Centre[] = [
  { id: 'c-1', name: 'Sydney Centre', city: 'Sydney', country: 'Australia', sevadarCount: 120, status: 'ACTIVE' },
  { id: 'c-2', name: 'Melbourne Centre', city: 'Melbourne', country: 'Australia', sevadarCount: 85, status: 'ACTIVE' },
  { id: 'c-3', name: 'Brisbane Centre', city: 'Brisbane', country: 'Australia', sevadarCount: 54, status: 'ACTIVE' },
  { id: 'c-4', name: 'Perth Centre', city: 'Perth', country: 'Australia', sevadarCount: 38, status: 'INACTIVE' },
]

export default function CentresPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Centres"
        description="Manage all RSSB seva centres (admin only)"
        action={
          <Button className="gap-2">
            <Plus className="h-4 w-4" />
            Add Centre
          </Button>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {PLACEHOLDER_CENTRES.map((centre) => (
          <Card key={centre.id}>
            <CardHeader className="pb-2">
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-2">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-100">
                    <Building2 className="h-4 w-4 text-slate-600" />
                  </div>
                  <CardTitle className="text-base">{centre.name}</CardTitle>
                </div>
                <Badge variant={centre.status === 'ACTIVE' ? 'default' : 'secondary'} className="text-xs">
                  {centre.status}
                </Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-slate-500">
              <span className="flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5" />
                {centre.city}, {centre.country}
              </span>
              <span className="flex items-center gap-1">
                <Users className="h-3.5 w-3.5" />
                {centre.sevadarCount} sevadars
              </span>
              <div className="pt-2">
                <Button variant="outline" size="sm" className="w-full text-xs">
                  Manage
                </Button>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  )
}
