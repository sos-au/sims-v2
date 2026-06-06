import { PageHeader } from '@/components/common/page-header'
import { FeedbackPanel, type LeadFeedbackEntry } from '@/components/rotation/feedback-panel'
import Link from 'next/link'
import { ArrowLeft } from 'lucide-react'

// Placeholder data
const PLACEHOLDER_FEEDBACK: LeadFeedbackEntry[] = [
  {
    id: 'fb-1',
    sevadarName: 'Rajesh Kumar',
    area: 'Langar Hall',
    rating: 4,
    comment: 'Very dedicated and always arrives on time. Works well with others.',
    submittedAt: '15 Jun 2025',
  },
  {
    id: 'fb-2',
    sevadarName: 'Priya Sharma',
    area: 'Registration',
    rating: 3,
    comment: 'Good attitude but sometimes needs direction on busy days.',
    submittedAt: '15 Jun 2025',
  },
  {
    id: 'fb-3',
    sevadarName: 'Meena Patel',
    area: 'Info Desk',
    rating: 5,
    comment: 'Outstanding seva. Very calm with sangat and highly knowledgeable.',
    submittedAt: '16 Jun 2025',
  },
]

interface PageProps {
  params: Promise<{ cycleId: string }>
}

export default async function FeedbackPage({ params }: PageProps) {
  const { cycleId } = await params

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Link
          href={`/dashboard/rotation/${cycleId}`}
          className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to board
        </Link>
      </div>

      <PageHeader
        title="Lead Feedback"
        description="Q3 2025 Rotation — Sydney Centre"
      />

      <div className="max-w-2xl">
        <FeedbackPanel feedback={PLACEHOLDER_FEEDBACK} />
      </div>
    </div>
  )
}
