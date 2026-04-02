import type { ConversionPayload } from '@/types/conversion'

/** Enterprise UI status — derived from pipeline output (not a raw backend enum). */
export type RunUiStatus = 'SUCCESS' | 'PARTIAL' | 'BLOCKED'

/**
 * BLOCKED: unsafe to push ERP — HIGH normalization conflict, unclassified MBOM rows,
 * or duplicate item_code under same parent (generation_warnings).
 * PARTIAL: completed with quarantined rows and/or non-blocking conflicts.
 * SUCCESS: clean run for push eligibility.
 */
export function deriveRunStatus(c: ConversionPayload): RunUiStatus {
  const conflicts = c.normalization_report?.conflicts ?? []
  const high = conflicts.some((x) => x.severity === 'HIGH')
  const unclassified = (c.mbom?.summary?.unclassified_count ?? 0) > 0
  const dupWarns = (c.generation_warnings ?? []).some((w) =>
    w.includes('Duplicate item_code'),
  )

  if (high || unclassified || dupWarns) return 'BLOCKED'

  const hasConflicts = conflicts.length > 0
  const rejected = (c.rejected_items?.length ?? 0) > 0
  if (c.status === 'partial_success' || rejected || hasConflicts) return 'PARTIAL'

  return 'SUCCESS'
}

export function isPushBlockedByRules(c: ConversionPayload): boolean {
  return deriveRunStatus(c) === 'BLOCKED'
}

export function pushBlockedReason(c: ConversionPayload): string | null {
  if (!isPushBlockedByRules(c)) return null
  const conflicts = c.normalization_report?.conflicts ?? []
  if (conflicts.some((x) => x.severity === 'HIGH')) {
    return 'Resolve HIGH-severity normalization conflicts before pushing.'
  }
  if ((c.mbom?.summary?.unclassified_count ?? 0) > 0) {
    return 'Unclassified items are present in the MBOM. Fix rules or source data.'
  }
  if ((c.generation_warnings ?? []).some((w) => w.includes('Duplicate item_code'))) {
    return 'Duplicate item codes under the same parent block ERP push.'
  }
  return 'Validation failed. Review issues before pushing.'
}
