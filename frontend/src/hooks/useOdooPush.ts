import { useCallback, useState } from 'react'

export type PushPhase = 'idle' | 'loading' | 'success' | 'failed'

export type OdooPushOptions = {
  /**
   * When the server no longer holds the conversion in RAM (restart, prior successful push),
   * re-run preview for the current grid so /push-to-odoo can proceed; then push retries once.
   */
  rehydrateServerStore?: () => Promise<boolean>
}

export function useOdooPush() {
  const [phase, setPhase] = useState<PushPhase>('idle')
  const [message, setMessage] = useState<string>('')

  const push = useCallback(async (token: string, options?: OdooPushOptions) => {
    setPhase('loading')
    setMessage('')

    const postPush = async () => {
      const fd = new FormData()
      fd.set('token', token)
      const resp = await fetch('/push-to-odoo', { method: 'POST', body: fd })
      const raw = await resp.text()
      let data: { ok?: boolean; error?: string; code?: string; summary?: unknown }
      try {
        data = JSON.parse(raw) as typeof data
      } catch {
        return {
          resp,
          parseError: true as const,
          raw,
        }
      }
      return { resp, data, parseError: false as const, raw }
    }

    try {
      let attempt = await postPush()
      if ('parseError' in attempt && attempt.parseError) {
        setPhase('failed')
        setMessage(
          `Server returned non-JSON (HTTP ${attempt.resp.status}). ${attempt.raw.slice(0, 200)}`,
        )
        return
      }
      if (!('data' in attempt)) return

      const missingStore =
        !attempt.data.ok &&
        attempt.resp.status === 400 &&
        (attempt.data.code === 'result_not_in_store' ||
          (attempt.data.error ?? '').includes('Server has no conversion'))

      if (missingStore && options?.rehydrateServerStore) {
        const ok = await options.rehydrateServerStore()
        if (ok) {
          attempt = await postPush()
          if ('parseError' in attempt && attempt.parseError) {
            setPhase('failed')
            setMessage(
              `Server returned non-JSON (HTTP ${attempt.resp.status}). ${attempt.raw.slice(0, 200)}`,
            )
            return
          }
        }
      }

      if (!('data' in attempt) || !attempt.data) {
        setPhase('failed')
        setMessage('Unknown response')
        return
      }

      const { data } = attempt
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
