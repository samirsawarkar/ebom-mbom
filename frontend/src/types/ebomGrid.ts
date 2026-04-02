export interface EbomGridRow {
  rowId: string
  item_code: string
  description: string
  qty: number
  unit: string
  category: string
  parent: string
}

export type IssueSeverity = 'ERROR' | 'WARNING'

export interface RowIssue {
  severity: IssueSeverity
  code: string
  message: string
}

export interface HistoryEntry {
  id: string
  label: string
  ts: number
  items: EbomGridRow[]
}

export interface ImpactSummary {
  lines: string[]
}

export function rowsToPayload(rows: EbomGridRow[]): Record<string, unknown>[] {
  return rows.map((r) => ({
    item_code: r.item_code.trim(),
    description: r.description,
    qty: r.qty,
    unit: r.unit.trim() || 'pcs',
    category: r.category.trim(),
    parent: r.parent.trim() || undefined,
  }))
}

export function cloneRows(rows: EbomGridRow[]): EbomGridRow[] {
  return rows.map((r) => ({ ...r }))
}

/** Map server `source_items` (no rowId) into grid rows with stable ids for the session. */
export function sourceItemsToRows(items: Record<string, unknown>[]): EbomGridRow[] {
  return items.map((d) => ({
    rowId: (typeof d._rowId === 'string' && d._rowId) || crypto.randomUUID(),
    item_code: String(d.item_code ?? ''),
    description: String(d.description ?? ''),
    qty: typeof d.qty === 'number' ? d.qty : Number(d.qty) || 0,
    unit: String(d.unit ?? 'pcs'),
    category: String(d.category ?? ''),
    parent: d.parent != null && d.parent !== '' ? String(d.parent) : '',
  }))
}
