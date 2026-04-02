import type { ConversionPayload, NormalizationConflict } from '@/types/conversion'
import type { EbomGridRow } from '@/types/ebomGrid'
import { unitHarmonizationConfidence } from '@/lib/unitHarmonization'

export type SeverityBucket = 'HIGH' | 'MEDIUM' | 'LOW'

export type ConflictCandidate = {
  description: string
  qty: number
  unit: string
  parent: string
  category: string
}

export type WorkbenchConflict = {
  id: string
  kind: 'normalization' | 'rejected' | 'generation' | 'unclassified'
  itemCode: string
  bucket: SeverityBucket
  /** Short list label (no internal jargon). */
  shortLabel: string
  /** One line for decision header. */
  summaryLine: string
  reasonKey: string
  candidates: ConflictCandidate[]
  /** Row ids in source grid matching this conflict (best effort). */
  matchedRowIds: string[]
  normalization?: NormalizationConflict
  rejectedIndex?: number
  genWarning?: string
}

const REASON_PLAIN: Record<string, string> = {
  parent_mismatch: 'Lines use different parents for the same part number.',
  incompatible_units: 'The same part number uses units that do not combine cleanly.',
  category_mismatch: 'Type labels differ for the same part number.',
  similarity_below_threshold: 'Descriptions look like different materials or specs.',
  spec_mismatch: 'Technical details do not line up for a single line item.',
  qty_spread_exceeds_tolerance: 'Quantities differ too much to merge safely.',
  possible_duplicate: 'More than one line shares this part number.',
}

function plainReason(reason: string): string {
  return REASON_PLAIN[reason] ?? 'These lines cannot be merged automatically.'
}

function snapToCand(raw: Record<string, unknown>): ConflictCandidate {
  return {
    description: String(raw.description ?? ''),
    qty: typeof raw.qty === 'number' ? raw.qty : Number(raw.qty) || 0,
    unit: String(raw.unit ?? ''),
    parent: raw.parent != null && String(raw.parent).trim() !== '' ? String(raw.parent) : '—',
    category: String(raw.category ?? '') || '—',
  }
}

/** Map normalization candidates to current grid rows (same item_code, best-effort match). */
export function matchRowsForNormalization(
  rows: EbomGridRow[],
  code: string,
  candidates: ConflictCandidate[],
): string[] {
  const c = code.trim()
  const pool = rows.filter((r) => r.item_code.trim() === c)
  const used = new Set<string>()
  const ids: string[] = []
  for (const cand of candidates) {
    const hit =
      pool.find(
        (r) =>
          !used.has(r.rowId) &&
          r.description === cand.description &&
          Math.abs(r.qty - cand.qty) < 1e-9 &&
          r.unit === cand.unit &&
          (r.parent || '') === (cand.parent === '—' ? '' : cand.parent) &&
          (r.category || '') === (cand.category === '—' ? '' : cand.category),
      ) ?? pool.find((r) => !used.has(r.rowId))
    if (hit) {
      used.add(hit.rowId)
      ids.push(hit.rowId)
    }
  }
  return ids
}

function bucketFromSeverity(s: string | undefined): SeverityBucket {
  const u = (s ?? '').toUpperCase()
  if (u === 'HIGH') return 'HIGH'
  if (u === 'MEDIUM') return 'MEDIUM'
  return 'LOW'
}

function humanLabelForNorm(c: NormalizationConflict): string {
  const rl = (c.reason_label ?? c.reason ?? '').toLowerCase()
  if (rl.includes('parent')) return 'different parent'
  if (rl.includes('unit')) return 'unit clash'
  if (rl.includes('semantic') || rl.includes('similarity')) return 'semantic clash'
  if (rl.includes('category')) return 'type mismatch'
  if (rl.includes('quantity') || rl.includes('qty')) return 'quantity spread'
  if (rl.includes('spec')) return 'spec clash'
  return 'duplicate lines'
}

export function buildWorkbenchConflicts(
  conversion: ConversionPayload,
  rows: EbomGridRow[],
): WorkbenchConflict[] {
  const out: WorkbenchConflict[] = []
  const conflicts = conversion.normalization_report?.conflicts ?? []

  conflicts.forEach((c, i) => {
    const rawCands = (c.candidates ?? []) as Record<string, unknown>[]
    const candidates = rawCands.map((x) => snapToCand(x))
    if (candidates.length < 2) return
    const code = (c.item_code ?? '').trim()
    const matchedRowIds = matchRowsForNormalization(rows, code, candidates)
    out.push({
      id: `norm-${code}-${i}`,
      kind: 'normalization',
      itemCode: code,
      bucket: bucketFromSeverity(c.severity),
      shortLabel: humanLabelForNorm(c),
      summaryLine: `Same part number on ${candidates.length} lines — which story is right?`,
      reasonKey: String(c.reason ?? 'unknown'),
      candidates,
      matchedRowIds,
      normalization: c,
    })
  })

  ;(conversion.rejected_items ?? []).forEach((rej, i) => {
    const code = (rej.item_code ?? '').trim() || '—'
    out.push({
      id: `rej-${i}`,
      kind: 'rejected',
      itemCode: code,
      bucket: 'HIGH',
      shortLabel: 'rejected line',
      summaryLine: 'This line was dropped from the build. Fix the data or adjust the part.',
      reasonKey: 'rejected',
      candidates: [
        {
          description: rej.description ?? '',
          qty: 0,
          unit: '—',
          parent: '—',
          category: '—',
        },
      ],
      matchedRowIds: rows.filter((r) => r.item_code.trim() === code).map((r) => r.rowId),
      rejectedIndex: i,
    })
  })

  ;(conversion.generation_warnings ?? []).forEach((w, i) => {
    if (!w.includes('Duplicate item_code')) return
    const m = w.match(/item_code\s+'([^']+)'/i)
    const code = m?.[1]?.trim() ?? '—'
    out.push({
      id: `gen-${i}`,
      kind: 'generation',
      itemCode: code,
      bucket: 'HIGH',
      shortLabel: 'duplicate under parent',
      summaryLine: 'BOM structure has the same child twice under one parent.',
      reasonKey: 'duplicate_under_parent',
      candidates: [],
      matchedRowIds: rows.filter((r) => r.item_code.trim() === code).map((r) => r.rowId),
      genWarning: w,
    })
  })

  ;(conversion.mbom.unclassified ?? []).forEach((u, ui) => {
    const code = (u.item_code ?? '').trim()
    if (!code) return
    out.push({
      id: `uncl-${ui}-${code}`,
      kind: 'unclassified',
      itemCode: code,
      bucket: 'MEDIUM',
      shortLabel: 'needs routing',
      summaryLine: 'This part is not routed to a clean assembly bucket yet.',
      reasonKey: 'unclassified',
      candidates: [
        {
          description: u.description ?? '',
          qty: u.qty,
          unit: u.unit ?? '—',
          parent: u.parent != null ? String(u.parent) : '—',
          category: u.category ?? '—',
        },
      ],
      matchedRowIds: rows.filter((r) => r.item_code.trim() === code).map((r) => r.rowId),
    })
  })

  return out
}

/** Yes/No clarity for the right rail. */
export function binaryDiff(c: WorkbenchConflict): {
  samePart: boolean
  sameSpec: boolean
  sameParent: boolean
} {
  if (c.kind !== 'normalization' || c.candidates.length < 2) {
    return { samePart: true, sameSpec: true, sameParent: true }
  }
  const cats = new Set(c.candidates.map((x) => x.category))
  const units = new Set(c.candidates.map((x) => x.unit))
  const parents = new Set(c.candidates.map((x) => x.parent))
  return {
    samePart: true,
    sameSpec: cats.size <= 1 && units.size <= 1,
    sameParent: parents.size <= 1,
  }
}

export function contextPlainText(c: WorkbenchConflict): {
  specLine: string
  reasonLine: string
} {
  if (c.kind === 'normalization') {
    const units = [...new Set(c.candidates.map((x) => x.unit))].join(' vs ')
    const cats = [...new Set(c.candidates.map((x) => x.category))].join(' vs ')
    return {
      specLine: `Type: ${cats} · Unit: ${units}`,
      reasonLine: plainReason(c.reasonKey),
    }
  }
  if (c.kind === 'rejected') {
    return {
      specLine: '—',
      reasonLine: c.summaryLine,
    }
  }
  return {
    specLine: c.itemCode,
    reasonLine: c.summaryLine,
  }
}

export type ConflictOption = {
  id: string
  title: string
  detail: string
  /** Machine key for apply */
  action:
    | 'merge_parent_0'
    | 'merge_parent_1'
    | 'keep_first_only'
    | 'split_part_numbers'
    | 'custom'
    | 'skip_kind'
    | 'tweaks_only'
}

export function buildOptions(c: WorkbenchConflict): ConflictOption[] {
  if (c.kind !== 'normalization' || c.candidates.length < 2) {
    return [
      {
        id: 'tw',
        title: 'Use the values I typed below',
        detail: 'Parent, quantity, description — saved to the source line.',
        action: 'tweaks_only',
      },
      {
        id: 'sk',
        title: 'Skip this one',
        detail: 'Come back later. No change.',
        action: 'skip_kind',
      },
    ]
  }

  const p0 = c.candidates[0]?.parent ?? '—'
  const p1 = c.candidates[1]?.parent ?? '—'
  const d0 = (c.candidates[0]?.description ?? 'Line 1').slice(0, 56)
  const d1 = (c.candidates[1]?.description ?? 'Line 2').slice(0, 56)

  const opts: ConflictOption[] = []

  if (c.reasonKey === 'parent_mismatch') {
    opts.push({
      id: 'm0',
      title: 'The first line’s assembly is correct',
      detail: `Roll into one line under parent ${p0} · quantities add up if units match.`,
      action: 'merge_parent_0',
    })
    opts.push({
      id: 'm1',
      title: 'The second line’s assembly is correct',
      detail: `Roll into one line under parent ${p1} · quantities add up if units match.`,
      action: 'merge_parent_1',
    })
  } else {
    opts.push({
      id: 'c0',
      title: 'The first line is the truth',
      detail: `${d0}${d0.length >= 56 ? '…' : ''}`,
      action: 'merge_parent_0',
    })
    opts.push({
      id: 'c1',
      title: 'The second line is the truth',
      detail: `${d1}${d1.length >= 56 ? '…' : ''}`,
      action: 'merge_parent_1',
    })
  }

  opts.push({
    id: 'sep',
    title: 'Keep both — they’re different parts',
    detail: 'Each story stays; the extra line gets its own part number.',
    action: 'split_part_numbers',
  })

  opts.push({
    id: 'k1',
    title: 'Only the first entry is real',
    detail: 'Remove the other line(s) for this part number.',
    action: 'keep_first_only',
  })

  opts.push({
    id: 'cust',
    title: 'I’ll type parent, qty, and description below',
    detail: 'No automatic merge — use the fields, then Apply fix.',
    action: 'custom',
  })

  return opts.slice(0, 5)
}


export type Recommendation = {
  optionIndex: number
  confidence: 'HIGH' | 'MEDIUM' | 'LOW'
  label: string
  /** 0–1 — batch auto-apply uses ≥ 0.95 */
  numericScore: number
}

export function recommendOption(c: WorkbenchConflict, options: ConflictOption[]): Recommendation {
  if (c.kind !== 'normalization') {
    return {
      optionIndex: 0,
      confidence: 'MEDIUM',
      label: 'Use the values I typed below',
      numericScore: 0.4,
    }
  }
  const uh = unitHarmonizationConfidence(c)
  if (uh != null && uh >= 0.95) {
    const idx = options.findIndex((o) => o.action === 'merge_parent_0')
    return {
      optionIndex: idx >= 0 ? idx : 0,
      confidence: 'HIGH',
      label: 'Unify lines — convert units to one canonical UoM',
      numericScore: uh,
    }
  }
  const blob = c.candidates.map((x) => x.description.toLowerCase()).join(' ')
  if (blob.includes('grease') && blob.includes('oil')) {
    const idx = options.findIndex((o) => o.action === 'split_part_numbers')
    return {
      optionIndex: idx >= 0 ? idx : 0,
      confidence: 'HIGH',
      label: 'Keep both (e.g. grease vs oil)',
      numericScore: 0.96,
    }
  }
  if (c.reasonKey === 'parent_mismatch') {
    const idx = options.findIndex((o) => o.action === 'split_part_numbers')
    return {
      optionIndex: idx >= 0 ? idx : 0,
      confidence: 'MEDIUM',
      label: 'Keep both as separate parts',
      numericScore: 0.55,
    }
  }
  const firstMerge = options.findIndex((o) => o.action.startsWith('merge_parent'))
  return {
    optionIndex: firstMerge >= 0 ? firstMerge : 0,
    confidence: 'LOW',
    label: options[firstMerge >= 0 ? firstMerge : 0]?.title ?? 'First choice',
    numericScore: 0.35,
  }
}
