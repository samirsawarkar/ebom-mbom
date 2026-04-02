import type { ConflictOption, WorkbenchConflict } from '@/lib/conflictWorkbenchModel'
import {
  dominantUnitFamily,
  sortUnitsByScale,
  sumCandidatesWithUnitConversion,
} from '@/lib/unitHarmonization'

export function safetyBandFromScore(score: number): 'Safe' | 'Review' | 'Risky' {
  if (score >= 0.95) return 'Safe'
  if (score >= 0.7) return 'Review'
  return 'Risky'
}

function effectiveSafetyBand(
  score: number,
  c: WorkbenchConflict,
  opt: ConflictOption,
  alignedWithRecommendation: boolean,
): 'Safe' | 'Review' | 'Risky' {
  if (!alignedWithRecommendation) return 'Review'
  if (opt.action === 'split_part_numbers' && c.reasonKey === 'parent_mismatch') return 'Review'
  return safetyBandFromScore(score)
}

function displayUnit(u: string): string {
  const t = u.trim()
  if (t.toLowerCase() === 'l') return 'L'
  return t
}

function orderedDistinctUnits(cands: { unit: string }[]): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const c of cands) {
    const u = c.unit.trim()
    if (!u) continue
    const k = u.toLowerCase()
    if (seen.has(k)) continue
    seen.add(k)
    out.push(u)
  }
  return out
}

function extractThreadDesignators(c: WorkbenchConflict): string | null {
  const found = new Set<string>()
  for (const cand of c.candidates) {
    const m = (cand.description || '').match(/\bM\d+(?:\.\d+)?\b/gi)
    if (m) m.forEach((x) => found.add(x.toUpperCase()))
  }
  const arr = [...found].sort()
  if (arr.length >= 2) return arr.join(' / ')
  return null
}

/** Grid rows before → after for this clash (engineer trust). */
export function rowTransitionLabel(c: WorkbenchConflict, opt: ConflictOption): string {
  const n = Math.max(1, c.matchedRowIds.length)
  if (opt.action === 'merge_parent_0' || opt.action === 'merge_parent_1' || opt.action === 'keep_first_only') {
    return `(${n}→1 rows)`
  }
  if (opt.action === 'split_part_numbers') {
    if (c.reasonKey === 'parent_mismatch') {
      return `(${n}→${n} rows)`
    }
    return n >= 2 ? `(1→${n} rows)` : `(${n}→${n} rows)`
  }
  return `(${n}→${n} rows)`
}

const REASON_SHORT: Record<string, string> = {
  parent_mismatch: 'parent mismatch',
  incompatible_units: 'unit mismatch',
  category_mismatch: 'category mismatch',
  similarity_below_threshold: 'semantic mismatch',
  spec_mismatch: 'spec conflict',
  type_tags_mismatch: 'type tags mismatch',
  cable_wire_distinction: 'cable vs wire',
  qty_spread_exceeds_tolerance: 'quantity spread',
  possible_duplicate: 'possible duplicate',
}

function skippedReasonPhrase(c: WorkbenchConflict): string {
  const k = c.reasonKey || ''
  return REASON_SHORT[k] ?? c.shortLabel ?? 'needs review'
}

/** Not auto-applied — queue item the batch left behind. */
export function formatSkippedLine(c: WorkbenchConflict): string {
  const code = c.itemCode.trim() || '—'
  const reason = skippedReasonPhrase(c)
  const tag = c.bucket === 'HIGH' ? '[Fix needed]' : '[Requires attention]'
  return `${code} → ${reason} ${tag}`
}

export type ResolveLineParams = {
  conflict: WorkbenchConflict
  option: ConflictOption
  /** Model score 0–1 for the applied recommendation path */
  numericScore: number
  /** If false (user picked non-recommended), safety shows Review */
  alignedWithRecommendation: boolean
}

/**
 * Full one-liner: action + [Safe|Review|Risky] + row counts.
 * Uses "merged quantities" for unit harmonization merges.
 */
export function formatResolvedSummaryLine(p: ResolveLineParams): string {
  const { conflict: c, option: opt, numericScore, alignedWithRecommendation } = p
  const band = effectiveSafetyBand(numericScore, c, opt, alignedWithRecommendation)
  const rows = rowTransitionLabel(c, opt)
  const tag = `[${band}]`

  const code = c.itemCode.trim() || '—'

  if (opt.action === 'split_part_numbers') {
    if (c.reasonKey === 'parent_mismatch') {
      return `${code} → split by parent ${tag} ${rows}`
    }
    const thread = extractThreadDesignators(c)
    if (thread) return `${code} → split (${thread}) ${tag} ${rows}`
    return `${code} → split (new part suffixes) ${tag} ${rows}`
  }

  if (opt.action === 'keep_first_only') {
    return `${code} → kept first line only ${tag} ${rows}`
  }

  if (opt.action === 'merge_parent_0' || opt.action === 'merge_parent_1') {
    if (c.reasonKey === 'incompatible_units') {
      const conv = sumCandidatesWithUnitConversion(c.candidates)
      const uq = orderedDistinctUnits(c.candidates)
      if (conv && uq.length >= 2) {
        const fam = dominantUnitFamily(c.candidates)
        const target = displayUnit(conv.unit)
        const sorted = sortUnitsByScale(uq)
        const uPart =
          uq.length === 2
            ? `${displayUnit(sorted[0]!)} → ${target}`
            : `${sorted.map(displayUnit).join(' + ')} → ${target}`
        if (fam === 'volume') {
          return `${code} → unit normalized (${uPart}) ${tag} ${rows}`
        }
        return `${code} → merged quantities (${uPart}) ${tag} ${rows}`
      }
      if (uq.length) {
        return `${code} → merged quantities (units: ${uq.map(displayUnit).join(', ')}) ${tag} ${rows}`
      }
      return `${code} → merged quantities ${tag} ${rows}`
    }
    if (c.reasonKey === 'parent_mismatch') {
      const idx = opt.action === 'merge_parent_0' ? 0 : 1
      const raw = (c.candidates[idx]?.parent ?? '').trim()
      const pl = !raw || raw === '—' ? 'top level' : raw
      return `${code} → merged under ${pl} ${tag} ${rows}`
    }
    return `${code} → merged ${tag} ${rows}`
  }

  return `${code} → updated ${tag} ${rows}`
}

