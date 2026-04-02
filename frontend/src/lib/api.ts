import type { WebConvertResponse } from '@/types/conversion'
import type { ConversionPayload } from '@/types/conversion'

export async function convertEbomFile(file: File): Promise<WebConvertResponse> {
  const fd = new FormData()
  fd.append('ebom_file', file)
  const resp = await fetch('/api/web/convert', { method: 'POST', body: fd })
  const data = (await resp.json()) as WebConvertResponse
  if (!resp.ok && !data.error) {
    return { ok: false, error: `HTTP ${resp.status}` }
  }
  return data
}

export async function previewEbomItems(
  token: string,
  items: Record<string, unknown>[],
): Promise<{ ok: boolean; conversion?: ConversionPayload; error?: string }> {
  const resp = await fetch('/api/web/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, items }),
  })
  const data = (await resp.json()) as {
    ok: boolean
    conversion?: ConversionPayload
    error?: string
  }
  if (!resp.ok && !data.error) {
    return { ok: false, error: `HTTP ${resp.status}` }
  }
  return data
}
