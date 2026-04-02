import type { EbomGridRow } from '@/types/ebomGrid'
import type { ConflictOption, WorkbenchConflict } from '@/lib/conflictWorkbenchModel'
import { sumCandidatesWithUnitConversion } from '@/lib/unitHarmonization'

export type LineTweaks = {
  parent: string
  qty: string
  description: string
}

function parentFromCand(p: string): string {
  if (!p || p === '—') return ''
  return p.trim()
}

/** Same part number twice under the same parent in the source grid. */
export function duplicateUnderSameParentWarning(nextRows: EbomGridRow[]): string | null {
  const key = (r: EbomGridRow) => `${r.item_code.trim()}|${(r.parent ?? '').trim()}`
  const counts = new Map<string, number>()
  for (const r of nextRows) {
    const c = r.item_code.trim()
    if (!c) continue
    const k = key(r)
    counts.set(k, (counts.get(k) ?? 0) + 1)
  }
  for (const n of counts.values()) {
    if (n > 1) return 'This will create duplicate under same parent.'
  }
  return null
}

function sumQtySameUnit(cands: WorkbenchConflict['candidates'], masterIdx: number): {
  qty: number
  unit: string
} {
  const u = cands[masterIdx]?.unit ?? 'pcs'
  if (!cands.every((c) => c.unit === u)) {
    return { qty: cands[masterIdx]?.qty ?? 0, unit: u }
  }
  const sum = cands.reduce((a, c) => a + c.qty, 0)
  return { qty: sum, unit: u }
}

/** Row that receives optional tweaks after a structural fix (first matched row). */
export function primaryRowIdAfterOption(
  conflict: WorkbenchConflict,
  option: ConflictOption,
): string | null {
  const ids = conflict.matchedRowIds
  if (!ids.length) return null
  if (option.action === 'keep_first_only' || option.action === 'merge_parent_0' || option.action === 'merge_parent_1')
    return ids[0]
  if (option.action === 'split_part_numbers') return ids[0]
  return ids[0]
}

function applyTweaksToRow(
  rows: EbomGridRow[],
  rowId: string | null,
  tweaks: LineTweaks,
): EbomGridRow[] {
  if (!rowId) return rows
  const qRaw = tweaks.qty.trim()
  const qtyParsed = qRaw === '' ? null : Number.parseFloat(qRaw)
  return rows.map((r) => {
    if (r.rowId !== rowId) return r
    return {
      ...r,
      parent: tweaks.parent.trim(),
      ...(tweaks.description.trim() !== '' ? { description: tweaks.description } : {}),
      ...(qtyParsed != null && !Number.isNaN(qtyParsed) ? { qty: qtyParsed } : {}),
    }
  })
}

/** Apply only inline fields to first matched row (non-merge conflicts). */
export function applyInlineTweaksOnly(
  rows: EbomGridRow[],
  conflict: WorkbenchConflict,
  tweaks: LineTweaks,
): EbomGridRow[] {
  const id = conflict.matchedRowIds[0]
  if (!id) return rows
  const parent = tweaks.parent.trim()
  const desc = tweaks.description
  const qRaw = tweaks.qty.trim()
  const qty = qRaw === '' ? null : Number.parseFloat(qRaw)
  return rows.map((r) => {
    if (r.rowId !== id) return r
    return {
      ...r,
      parent,
      ...(desc !== '' ? { description: desc } : {}),
      ...(qty != null && !Number.isNaN(qty) ? { qty } : {}),
    }
  })
}

export function computeSingleRowTweakImpact(
  before: EbomGridRow[],
  after: EbomGridRow[],
  rowId: string,
): string[] {
  const b = before.find((r) => r.rowId === rowId)
  const a = after.find((r) => r.rowId === rowId)
  if (!b || !a) return ['Source line updated']
  const lines: string[] = []
  if (b.parent !== a.parent) lines.push(`Parent set to ${a.parent || '(top level)'}`)
  if (Math.abs(b.qty - a.qty) > 1e-9) lines.push(`Qty set to ${a.qty}`)
  if (b.description !== a.description) lines.push('Description updated')
  return lines.length ? lines : ['No visible change']
}

export function computeImpactLines(
  before: EbomGridRow[],
  after: EbomGridRow[],
  conflict: WorkbenchConflict,
  option: ConflictOption,
): string[] {
  const lines: string[] = []
  if (after.length < before.length) {
    lines.push(`Removed ${before.length - after.length} duplicate line(s)`)
  }
  if (after.length > before.length) {
    lines.push(`Added ${after.length - before.length} line(s)`)
  }
  const cb = new Set(before.map((r) => r.item_code.trim()).filter(Boolean))
  const ca = new Set(after.map((r) => r.item_code.trim()).filter(Boolean))
  const addedCodes = [...ca].filter((c) => !cb.has(c))
  if (addedCodes.length) {
    lines.push(`${addedCodes.length} part number(s) created: ${addedCodes.join(', ')}`)
  }
  if (option.action === 'split_part_numbers') {
    lines.push('Both stories kept as separate parts')
  }
  if (option.action === 'merge_parent_0' || option.action === 'merge_parent_1') {
    const idx = option.action === 'merge_parent_0' ? 0 : 1
    const p = parentFromCand(conflict.candidates[idx]?.parent ?? '')
    lines.push(`Single line kept · parent set to ${p || '(top level)'}`)
  }
  if (option.action === 'keep_first_only') {
    lines.push('Only the first line kept')
  }
  if (lines.length === 0) {
    lines.push('Source lines updated')
  }
  return lines
}

export function applyConflictOption(
  rows: EbomGridRow[],
  conflict: WorkbenchConflict,
  option: ConflictOption,
  tweaks?: LineTweaks,
): { rows: EbomGridRow[]; warning: string | null } {
  if (option.action === 'skip_kind') {
    return { rows, warning: null }
  }

  const ids = conflict.matchedRowIds
  const cands = conflict.candidates
  if (conflict.kind !== 'normalization' || ids.length < 2 || cands.length < 2) {
    return { rows, warning: null }
  }

  let next = [...rows]

  const mergeMaster = (masterIdx: number) => {
    const parent = parentFromCand(cands[masterIdx]?.parent ?? '')
    const desc = cands[masterIdx]?.description ?? ''
    const cat = cands[masterIdx]?.category === '—' ? '' : cands[masterIdx]?.category ?? ''
    const converted =
      conflict.reasonKey === 'incompatible_units'
        ? sumCandidatesWithUnitConversion(cands)
        : null
    const { qty, unit } = converted ?? sumQtySameUnit(cands, masterIdx)
    const keepId = ids[0]
    const drop = new Set(ids.slice(1))
    next = next
      .filter((r) => !drop.has(r.rowId))
      .map((r) =>
        r.rowId === keepId
          ? {
              ...r,
              description: desc || r.description,
              qty,
              unit,
              category: cat,
              parent: parent,
            }
          : r,
      )
  }

  if (option.action === 'merge_parent_0') mergeMaster(0)
  else if (option.action === 'merge_parent_1') mergeMaster(1)
  else if (option.action === 'keep_first_only') {
    const drop = new Set(ids.slice(1))
    next = next.filter((r) => !drop.has(r.rowId))
  } else if (option.action === 'split_part_numbers') {
    const base = conflict.itemCode.trim()
    ids.forEach((id, i) => {
      if (i === 0) return
      const suffix = `-R${i + 1}`
      next = next.map((r) =>
        r.rowId === id ? { ...r, item_code: `${base}${suffix}` } : r,
      )
    })
  } else if (option.action === 'custom') {
    const id = ids[0] ?? null
    if (tweaks && id) next = applyTweaksToRow(next, id, tweaks)
    const w = duplicateUnderSameParentWarning(next)
    return { rows: next, warning: w }
  }

  const primary = primaryRowIdAfterOption(conflict, option)
  if (tweaks && primary && (tweaks.parent !== '' || tweaks.description !== '' || tweaks.qty !== '')) {
    next = applyTweaksToRow(next, primary, tweaks)
  }

  const warning = duplicateUnderSameParentWarning(next)
  return { rows: next, warning }
}
