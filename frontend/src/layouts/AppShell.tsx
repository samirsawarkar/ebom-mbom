import type { ReactNode } from 'react'

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="vinyas-app-shell relative flex min-h-screen flex-col">
      <div
        className="vinyas-grid-overlay pointer-events-none absolute inset-0 opacity-[0.65] dark:opacity-40"
        aria-hidden
      />
      <div className="relative flex min-h-screen flex-col">{children}</div>
    </div>
  )
}
