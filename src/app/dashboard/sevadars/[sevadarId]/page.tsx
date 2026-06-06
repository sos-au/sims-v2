import { PageHeader } from '@/components/common/page-header'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { ArrowLeft, User, MapPin, Calendar } from 'lucide-react'
import Link from 'next/link'


interface PageProps {
  params: Promise<{ sevadarId: string }>
}

export default async function SevadarProfilePage({ params }: PageProps) {
  const { sevadarId: _sevadarId } = await params

  // Placeholder data — replace with API fetch
  const sevadar = {
    id: _sevadarId,
    name: 'Rajesh Kumar',
    gender: 'Male',
    status: 'ACTIVE' as const,
    centreName: 'Sydney Centre',
    currentArea: 'Langar Hall',
    areaStartDate: '01 Jan 2025',
    phone: '+61 4XX XXX XXX',
    email: 'rajesh@example.com',
    wednesdayAvailable: true,
    history: [
      { period: 'Q1 2025', area: 'Langar Hall', action: 'KEEP' },
      { period: 'Q4 2024', area: 'Registration', action: 'ROTATE' },
      { period: 'Q3 2024', area: 'Registration', action: 'KEEP' },
    ],
  }

  return (
    <div className="space-y-6 max-w-3xl">
      <div className="flex items-center gap-3">
        <Link
          href="/dashboard/sevadars"
          className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to sevadars
        </Link>
      </div>

      <PageHeader
        title={sevadar.name}
        description={sevadar.centreName}
        action={
          <Badge variant={sevadar.status === 'ACTIVE' ? 'default' : 'secondary'}>
            {sevadar.status}
          </Badge>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {/* Profile card */}
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <User className="h-4 w-4" /> Profile
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex justify-between">
              <span className="text-slate-500">Gender</span>
              <span className="text-slate-900">{sevadar.gender}</span>
            </div>
            <Separator />
            <div className="flex justify-between">
              <span className="text-slate-500">Phone</span>
              <span className="text-slate-900">{sevadar.phone}</span>
            </div>
            <Separator />
            <div className="flex justify-between">
              <span className="text-slate-500">Email</span>
              <span className="text-slate-900">{sevadar.email}</span>
            </div>
            <Separator />
            <div className="flex justify-between">
              <span className="text-slate-500">Wednesday Available</span>
              <Badge variant={sevadar.wednesdayAvailable ? 'default' : 'outline'}>
                {sevadar.wednesdayAvailable ? 'Yes' : 'No'}
              </Badge>
            </div>
          </CardContent>
        </Card>

        {/* Current assignment */}
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <MapPin className="h-4 w-4" /> Current Assignment
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex justify-between">
              <span className="text-slate-500">Area</span>
              <span className="font-medium text-slate-900">{sevadar.currentArea}</span>
            </div>
            <Separator />
            <div className="flex justify-between">
              <span className="text-slate-500">Since</span>
              <span className="text-slate-900">{sevadar.areaStartDate}</span>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Rotation history */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <Calendar className="h-4 w-4" /> Rotation History
          </CardTitle>
        </CardHeader>
        <CardContent>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left border-b border-slate-100">
                <th className="pb-2 text-slate-500 font-medium">Period</th>
                <th className="pb-2 text-slate-500 font-medium">Area</th>
                <th className="pb-2 text-slate-500 font-medium">Action</th>
              </tr>
            </thead>
            <tbody>
              {sevadar.history.map((h, i) => (
                <tr key={i} className="border-b border-slate-50">
                  <td className="py-2.5 text-slate-700">{h.period}</td>
                  <td className="py-2.5 text-slate-700">{h.area}</td>
                  <td className="py-2.5">
                    <Badge variant="outline" className="text-xs">{h.action}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  )
}
