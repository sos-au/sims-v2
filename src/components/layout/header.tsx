'use client'

import { UserButton } from '@clerk/nextjs'
import { Building2, ChevronDown } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useCurrentCentre } from '@/hooks/use-current-centre'

// Placeholder centres — in production these come from the API
const DEMO_CENTRES = [
  { id: 'centre-1', name: 'Sydney Centre' },
  { id: 'centre-2', name: 'Melbourne Centre' },
  { id: 'centre-3', name: 'Brisbane Centre' },
]

export function Header() {
  const { currentCentre, switchCentre } = useCurrentCentre()

  return (
    <header className="flex h-14 items-center justify-between border-b border-slate-200 bg-white px-6">
      {/* Centre switcher */}
      <DropdownMenu>
        <DropdownMenuTrigger className="inline-flex items-center gap-2 rounded-md px-2 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100 transition-colors outline-none">
          <Building2 className="h-4 w-4 text-slate-400" />
          {currentCentre?.name ?? 'Select Centre'}
          <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-48">
          {DEMO_CENTRES.map((centre) => (
            <DropdownMenuItem
              key={centre.id}
              onClick={() => switchCentre(centre)}
              className="cursor-pointer"
            >
              {centre.name}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>

      {/* User menu */}
      <UserButton />
    </header>
  )
}
