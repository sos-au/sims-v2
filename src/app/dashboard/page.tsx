import { PageHeader } from '@/components/common/page-header'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Calendar, Users, ListOrdered, Building2 } from 'lucide-react'
import Link from 'next/link'

const quickLinks = [
  {
    title: 'Rotation Cycles',
    description: 'View and manage sevadar rotation cycles',
    href: '/dashboard/rotation',
    icon: Calendar,
    color: 'text-brand-blue',
    bg: 'bg-blue-50',
  },
  {
    title: 'Sevadars',
    description: 'Browse sevadar profiles and assignments',
    href: '/dashboard/sevadars',
    icon: Users,
    color: 'text-emerald-600',
    bg: 'bg-emerald-50',
  },
  {
    title: 'Waitlist',
    description: 'Manage sevadars waiting for assignment',
    href: '/dashboard/waitlist',
    icon: ListOrdered,
    color: 'text-amber-600',
    bg: 'bg-amber-50',
  },
  {
    title: 'Centres',
    description: 'Administer centre settings and areas',
    href: '/dashboard/centres',
    icon: Building2,
    color: 'text-slate-600',
    bg: 'bg-slate-100',
  },
]

export default function DashboardPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Dashboard"
        description="Welcome to SIMS — Seva Information Management System"
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {quickLinks.map((link) => {
          const Icon = link.icon
          return (
            <Link key={link.href} href={link.href}>
              <Card className="hover:shadow-md transition-shadow cursor-pointer h-full">
                <CardHeader className="pb-2">
                  <div className={`inline-flex h-10 w-10 items-center justify-center rounded-lg ${link.bg}`}>
                    <Icon className={`h-5 w-5 ${link.color}`} />
                  </div>
                </CardHeader>
                <CardContent>
                  <CardTitle className="text-base">{link.title}</CardTitle>
                  <p className="text-sm text-slate-500 mt-1">{link.description}</p>
                </CardContent>
              </Card>
            </Link>
          )
        })}
      </div>
    </div>
  )
}
