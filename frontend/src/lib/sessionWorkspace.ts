import type { ConversionPayload } from '@/types/conversion'
import type { EbomGridRow } from '@/types/ebomGrid'

const KEY = 'ebom_vinyas_workspace_v2'

export interface WorkspaceSnapshot {
  token: string
  conversion: ConversionPayload
  sourceItems?: EbomGridRow[]
}

export function persistWorkspace(
  token: string,
  conversion: ConversionPayload,
  sourceItems?: EbomGridRow[],
): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ token, conversion, sourceItems }))
  } catch {
    /* ignore quota */
  }
}

export function loadWorkspace(): WorkspaceSnapshot | null {
  try {
    const raw = sessionStorage.getItem(KEY)
    if (!raw) return null
    const v = JSON.parse(raw) as WorkspaceSnapshot
    if (!v?.token || !v?.conversion) return null
    return v
  } catch {
    return null
  }
}

export function clearWorkspace(): void {
  sessionStorage.removeItem(KEY)
}
