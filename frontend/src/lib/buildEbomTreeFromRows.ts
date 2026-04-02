import type { EbomGridRow } from '@/types/ebomGrid'

export function isEbomRootParent(parent: string | undefined, productCode: string): boolean {
  const s = (parent ?? '').trim()
  if (!s) return true
  if (s.toUpperCase() === 'FINAL') return true
  if (s === productCode.trim()) return true
  return false
}

/** Direct child rows whose `parent` field equals this item_code (exact match). */
export function ebomChildrenOf(rows: EbomGridRow[], parentItemCode: string): EbomGridRow[] {
  const p = parentItemCode.trim()
  return rows.filter((r) => (r.parent ?? '').trim() === p)
}

/** Rows attached to the virtual product root (EBOM top level). */
export function ebomRootRows(rows: EbomGridRow[], productCode: string): EbomGridRow[] {
  return rows.filter((r) => isEbomRootParent(r.parent, productCode))
}
