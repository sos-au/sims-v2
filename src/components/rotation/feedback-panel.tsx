'use client'

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { Star } from 'lucide-react'

export interface LeadFeedbackEntry {
  id: string
  sevadarName: string
  area: string
  rating: number
  comment: string
  submittedAt: string
}

interface FeedbackPanelProps {
  feedback: LeadFeedbackEntry[]
}

function StarRating({ rating }: { rating: number }) {
  return (
    <div className="flex gap-0.5">
      {[1, 2, 3, 4, 5].map((n) => (
        <Star
          key={n}
          className={`h-4 w-4 ${n <= rating ? 'fill-amber-400 text-amber-400' : 'text-slate-200'}`}
        />
      ))}
    </div>
  )
}

export function FeedbackPanel({ feedback }: FeedbackPanelProps) {
  if (feedback.length === 0) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-slate-400 text-sm">
          No feedback submitted yet.
        </CardContent>
      </Card>
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Lead Feedback</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {feedback.map((entry, idx) => (
          <div key={entry.id}>
            {idx > 0 && <Separator className="mb-4" />}
            <div className="flex items-start justify-between">
              <div>
                <p className="font-medium text-sm text-slate-900">{entry.sevadarName}</p>
                <p className="text-xs text-slate-500">{entry.area}</p>
              </div>
              <div className="flex flex-col items-end gap-1">
                <StarRating rating={entry.rating} />
                <Badge variant="outline" className="text-xs">{entry.submittedAt}</Badge>
              </div>
            </div>
            {entry.comment && (
              <p className="mt-2 text-sm text-slate-600 leading-relaxed">{entry.comment}</p>
            )}
          </div>
        ))}
      </CardContent>
    </Card>
  )
}
