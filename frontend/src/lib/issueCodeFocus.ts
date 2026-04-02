import type { RowIssue } from '@/types/ebomGrid'

/** Grid column ids used by EbomDataGrid / TanStack column accessor ids. */
export type GridFocusColumnId =
  | 'item_code'
  | 'description'
  | 'qty'
  | 'unit'
  | 'parent'
  | 'category'

/** Map row validation / ERP issue codes to columns users should edit. */
export function columnsForIssueCode(code: string): GridFocusColumnId[] {
  switch (code) {
    case 'unit_mismatch':
    case 'spec_conflict':
      return ['qty', 'unit', 'category']
    case 'quantity_anomaly':
      return ['qty']
    case 'orphan_parent':
      return ['parent', 'item_code']
    case 'duplicate_item_code':
    case 'duplicate_structure':
      return ['item_code', 'description']
    case 'namespace_fallback':
    case 'low_confidence_classification':
      return ['category', 'description']
    case 'missing_item_code':
      return ['item_code']
    case 'unclassified_material':
    case 'production_safety':
    case 'unclassified':
      return ['category', 'description', 'item_code']
    default:
      return ['item_code', 'description']
  }
}

export function shouldOpenNormalizeUnitsForIssue(code: string): boolean {
  return code === 'unit_mismatch' || code === 'spec_conflict'
}

/** Active focus hints for the line sheet (grid + bulk unit bar). */
export type LineSheetFocusPayload = {
  rowIds: string[]
  columns: GridFocusColumnId[]
  openNormalizeToolbar: boolean
}

export function rowIdsWithIssueCode(
  map: Map<string, RowIssue[]>,
  code: string,
  severities: ('ERROR' | 'WARNING')[] = ['ERROR', 'WARNING'],
): string[] {
  const out: string[] = []
  for (const [rowId, issues] of map) {
    if (issues.some((i) => severities.includes(i.severity) && i.code === code)) out.push(rowId)
  }
  return out
}
