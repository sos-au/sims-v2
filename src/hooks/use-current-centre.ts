'use client'

import { useState, useEffect } from 'react'

export interface Centre {
  id: string
  name: string
}

// In a real implementation this would be backed by React Context
// and persisted to localStorage / server
export function useCurrentCentre() {
  const [currentCentre, setCurrentCentre] = useState<Centre | null>(null)

  useEffect(() => {
    const stored = localStorage.getItem('sims_current_centre')
    if (stored) {
      try {
        setCurrentCentre(JSON.parse(stored) as Centre)
      } catch {
        // ignore parse errors
      }
    }
  }, [])

  const switchCentre = (centre: Centre) => {
    setCurrentCentre(centre)
    localStorage.setItem('sims_current_centre', JSON.stringify(centre))
  }

  return { currentCentre, switchCentre }
}
