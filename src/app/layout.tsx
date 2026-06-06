import type { Metadata } from 'next'
import { Geist, Geist_Mono } from 'next/font/google'
import { ClerkProvider } from '@clerk/nextjs'
import { ReactQueryProvider } from '@/components/providers/react-query-provider'
import { Toaster } from '@/components/ui/sonner'
import { DEV_NO_AUTH } from '@/lib/auth-config'
import './globals.css'

const geistSans = Geist({
  variable: '--font-geist-sans',
  subsets: ['latin'],
})

const geistMono = Geist_Mono({
  variable: '--font-geist-mono',
  subsets: ['latin'],
})

export const metadata: Metadata = {
  title: 'SIMS — Seva Information Management System',
  description: 'Manage sevadar rotations, assignments, and waitlists',
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  const tree = (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col bg-slate-50">
        <ReactQueryProvider>
          {children}
        </ReactQueryProvider>
        <Toaster />
      </body>
    </html>
  )

  // In local dev-no-auth mode we skip ClerkProvider entirely (no key required).
  return DEV_NO_AUTH ? tree : <ClerkProvider>{tree}</ClerkProvider>
}
