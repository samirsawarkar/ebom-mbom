import type { ConversionPayload } from '@/types/conversion'
import type { EbomGridRow, RowIssue } from '@/types/ebomGrid'

function add(
  map: Map<string, RowIssue[]>,
  rowId: string,
  issue: RowIssue,
) {
  const list = map.get(rowId) ?? []
  list.push(issue)
  map.set(rowId, list)
}

function rowsForCode(rows: EbomGridRow[], code: string): EbomGridRow[] {
  const c = code.trim()
  return rows.filter((r) => r.item_code.trim() === c)
}

/** Hyphen-separated industrial-style parent (missing row in partial BOM is normal). */
function looksIndustrialParent(p: string): boolean {
  return /^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$/i.test(p.trim())
}

/** Map server + local signals to per-row issues (keyed by rowId). */
export function buildRowIssueMap(
  rows: EbomGridRow[],
  conversion: ConversionPayload | null,
): Map<string, RowIssue[]> {
  const map = new Map<string, RowIssue[]>()
  const codes = new Set(rows.map((r) => r.item_code.trim()).filter(Boolean))

  for (const r of rows) {
    if (r.description.includes('__NS') || r.category.includes('__NS')) {
      add(map, r.rowId, {
        severity: 'WARNING',
        code: 'namespace_fallback',
        message: '__NS fallback — verify classification.',
      })
    }
  }

  for (const r of rows) {
    if (!r.item_code.trim()) {
      add(map, r.rowId, {
        severity: 'ERROR',
        code: 'missing_item_code',
        message: 'item_code is mandatory.',
      })
    }
    if (Number.isNaN(r.qty) || r.qty <= 0) {
      add(map, r.rowId, {
        severity: 'ERROR',
        code: 'quantity_anomaly',
        message: 'Quantity must be greater than 0.',
      })
    }
    const p = r.parent.trim()
    if (p && p.toUpperCase() !== 'FINAL' && !codes.has(p)) {
      const sev = looksIndustrialParent(p) ? 'WARNING' : 'ERROR'
      add(map, r.rowId, {
        severity: sev,
        code: 'orphan_parent',
        message: looksIndustrialParent(p)
          ? `Parent "${p}" not in grid — verify partial BOM / import (industrial-style code).`
          : `Parent "${p}" is not an item_code in this BOM.`,
      })
    }
  }

  if (!conversion) return map

  for (const rej of conversion.rejected_items ?? []) {
    const code = (rej.item_code ?? '').trim()
    const reason = (rej.reason ?? '').toLowerCase()
    let ic = 'unclassified_material'
    if (reason.includes('missing')) ic = 'missing_item_code'
    else if (reason.includes('invalid_quantity') || reason.includes('quantity'))
      ic = 'quantity_anomaly'
    else if (reason.includes('production_safety')) ic = 'production_safety'
    const msg = rej.reason || 'Rejected from pipeline'
    for (const row of rowsForCode(rows, code)) {
      add(map, row.rowId, { severity: 'ERROR', code: ic, message: msg })
    }
    if (!code) {
      for (const row of rows.filter((x) => !x.item_code.trim())) {
        add(map, row.rowId, { severity: 'ERROR', code: 'missing_item_code', message: msg })
      }
    }
  }

  for (const c of conversion.normalization_report?.conflicts ?? []) {
    const sev = c.severity === 'HIGH' ? 'ERROR' : 'WARNING'
    const code =
      c.severity === 'HIGH' ? 'spec_conflict' : 'unit_mismatch'
    const msg = c.reason_label ?? c.reason ?? 'Normalization conflict'
    for (const row of rowsForCode(rows, c.item_code ?? '')) {
      add(map, row.rowId, { severity: sev, code, message: msg })
    }
  }

  const lowQ = (conversion.classification_report?.classification_low_quarantine ??
    []) as { item_code?: string; reason?: string }[]
  for (const q of lowQ) {
    const code = (q.item_code ?? '').trim()
    for (const row of rowsForCode(rows, code)) {
      add(map, row.rowId, {
        severity: 'WARNING',
        code: 'low_confidence_classification',
        message: q.reason ?? 'Routed to UN-001 pending review.',
      })
    }
  }

  const rr = conversion.resolution_report as Record<string, unknown> | undefined
  const preQ = (rr?.prevalidation as { quarantined?: { item_code?: string; reason?: string; severity?: string }[] })
    ?.quarantined
  for (const q of preQ ?? []) {
    if (q.severity !== 'HIGH') continue
    for (const row of rowsForCode(rows, q.item_code ?? '')) {
      add(map, row.rowId, {
        severity: 'ERROR',
        code: q.reason === 'invalid_unit' ? 'unit_mismatch' : 'spec_conflict',
        message: q.reason ?? 'Prevalidation',
      })
    }
  }

  if ((conversion.mbom.summary?.unclassified_count ?? 0) > 0) {
    for (const u of conversion.mbom.unclassified ?? []) {
      for (const row of rowsForCode(rows, u.item_code ?? '')) {
        add(map, row.rowId, {
          severity: 'ERROR',
          code: 'unclassified_material',
          message: 'Item appears in unclassified MBOM bucket.',
        })
      }
    }
  }

  for (const q of conversion.production_safety_report?.quarantined ?? []) {
    if (q.severity !== 'HIGH') continue
    for (const row of rowsForCode(rows, q.item_code ?? '')) {
      add(map, row.rowId, {
        severity: 'ERROR',
        code: 'production_safety',
        message: q.reason ?? 'Production safety quarantine',
      })
    }
  }

  return map
}

export type NodeHealth = 'error' | 'warn' | 'ok'

/** Worst issue per item_code for tree nodes (multiple grid rows may share a code). */
export function healthByItemCode(
  rows: EbomGridRow[],
  issueMap: Map<string, RowIssue[]>,
): Map<string, NodeHealth> {
  const m = new Map<string, NodeHealth>()
  for (const r of rows) {
    const c = r.item_code.trim()
    if (!c) continue
    const issues = issueMap.get(r.rowId) ?? []
    for (const i of issues) {
      const cur = m.get(c) ?? 'ok'
      if (i.severity === 'ERROR') m.set(c, 'error')
      else if (i.severity === 'WARNING' && cur !== 'error') m.set(c, 'warn')
    }
  }
  return m
}

export function hasBlockingRowIssues(map: Map<string, RowIssue[]>): boolean {
  for (const list of map.values()) {
    if (list.some((i) => i.severity === 'ERROR')) return true
  }
  return false
}

export function collectErpBlockReasons(
  issueMap: Map<string, RowIssue[]>,
  conversion: ConversionPayload | null,
): string[] {
  const out = new Set<string>()
  for (const list of issueMap.values()) {
    for (const i of list) {
      if (i.severity === 'ERROR') out.add(i.code)
    }
  }
  if (!conversion) return [...out].sort()
  const rep = conversion.classification_report as Record<string, unknown> | undefined
  if (rep?.production_safety_block_erp) out.add('production_safety')
  if (rep?.resolution_block_erp) out.add('resolution_block')
  if (rep?.quantity_safety_block_erp) out.add('quantity_anomaly')
  return [...out].sort()
}
