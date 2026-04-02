import type { EbomGridRow } from '@/types/ebomGrid'

export type RowDiff =
  | { kind: 'added'; row: EbomGridRow }
  | { kind: 'removed'; row: EbomGridRow }
  | {
      kind: 'modified'
      before: EbomGridRow
      after: EbomGridRow
      fields: string[]
    }

function rowSignature(r: EbomGridRow): string {
  return `${r.item_code}|${r.description}|${r.qty}|${r.unit}|${r.category}|${r.parent}`
}

/** Diff by stable rowId where possible; fall back to index for legacy rows. */
export function diffRows(original: EbomGridRow[], current: EbomGridRow[]): RowDiff[] {
  const origById = new Map(original.map((r) => [r.rowId, r]))
  const curById = new Map(current.map((r) => [r.rowId, r]))
  const out: RowDiff[] = []

  for (const r of original) {
    if (!curById.has(r.rowId)) out.push({ kind: 'removed', row: r })
  }
  for (const r of current) {
    if (!origById.has(r.rowId)) {
      out.push({ kind: 'added', row: r })
      continue
    }
    const o = origById.get(r.rowId)!
    if (rowSignature(o) !== rowSignature(r)) {
      const fields: string[] = []
      if (o.item_code !== r.item_code) fields.push('item_code')
      if (o.description !== r.description) fields.push('description')
      if (o.qty !== r.qty) fields.push('qty')
      if (o.unit !== r.unit) fields.push('unit')
      if (o.category !== r.category) fields.push('category')
      if (o.parent !== r.parent) fields.push('parent')
      out.push({ kind: 'modified', before: o, after: r, fields })
    }
  }
  return out
}
