import { useCallback, useState } from 'react'

export type PushPhase = 'idle' | 'loading' | 'success' | 'failed'

export function useOdooPush() {
  const [phase, setPhase] = useState<PushPhase>('idle')
  const [message, setMessage] = useState<string>('')

  const push = useCallback(async (token: string) => {
    setPhase('loading')
    setMessage('')
    const fd = new FormData()
    fd.set('token', token)
    try {
      const resp = await fetch('/push-to-odoo', { method: 'POST', body: fd })
      const raw = await resp.text()
      let data: { ok?: boolean; error?: string; summary?: unknown }
      try {
        data = JSON.parse(raw) as typeof data
      } catch {
        setPhase('failed')
        setMessage(
          `Server returned non-JSON (HTTP ${resp.status}). ${raw.slice(0, 200)}`,
        )
        return
      }
      if (data.ok) {
        setPhase('success')
        setMessage(formatSuccessSummary(data.summary))
      } else {
        setPhase('failed')
        setMessage(data.error ?? 'Unknown error')
      }
    } catch (e) {
      setPhase('failed')
      setMessage(e instanceof Error ? e.message : 'Network error')
    }
  }, [])

  const reset = useCallback(() => {
    setPhase('idle')
    setMessage('')
  }, [])

  return { phase, message, push, reset }
}

function formatSuccessSummary(summary: unknown): string {
  if (!summary || typeof summary !== 'object') return 'Push completed.'
  const s = summary as {
    product?: { id?: number; bom_id?: number }
    assemblies?: { name?: string; bom_id?: number; lines?: unknown[] }[]
  }
  const parts: string[] = []
  if (s.product) {
    parts.push(
      `Product id=${s.product.id ?? '—'} bom_id=${s.product.bom_id ?? '—'}`,
    )
  }
  for (const a of s.assemblies ?? []) {
    parts.push(
      `Assembly ${a.name ?? '—'} bom_id=${a.bom_id ?? '—'} (${(a.lines ?? []).length} lines)`,
    )
  }
  return parts.join('\n') || 'Push completed.'
}
