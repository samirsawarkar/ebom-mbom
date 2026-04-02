import type { WorkbenchConflict } from '@/lib/conflictWorkbenchModel'

type Family = 'mass' | 'volume' | 'length'

const MASS: Record<string, number> = { g: 0.001, kg: 1 }
const VOL: Record<string, number> = { ml: 0.001, l: 1 }
const LEN: Record<string, number> = { mm: 0.001, cm: 0.01, m: 1 }

function familyForUnit(u: string): { family: Family; factorToBase: number; canonical: string } | null {
  const x = u.trim().toLowerCase()
  if (x in MASS) return { family: 'mass', factorToBase: MASS[x], canonical: 'kg' }
  if (x in VOL) return { family: 'volume', factorToBase: VOL[x], canonical: 'l' }
  if (x in LEN) return { family: 'length', factorToBase: LEN[x], canonical: 'm' }
  return null
}

/** Same description, different units only within mass / volume / length — safe to auto-merge with conversion. */
export function unitHarmonizationConfidence(c: WorkbenchConflict): number | null {
  if (c.kind !== 'normalization' || c.reasonKey !== 'incompatible_units') return null
  if (c.candidates.length < 2) return null
  const descs = new Set(c.candidates.map((x) => (x.description ?? '').trim()))
  if (descs.size !== 1 || !([...descs][0]?.length)) return null
  const fams = c.candidates.map((x) => familyForUnit(x.unit))
  if (fams.some((f) => !f)) return null
  const f0 = fams[0]!
  if (!fams.every((f) => f!.family === f0.family)) return null
  const units = new Set(c.candidates.map((x) => x.unit.trim().toLowerCase()))
  if (units.size < 2) return null
  return 0.97
}

/** Single SI family across candidates (after unit trim), or null. */
export function dominantUnitFamily(
  cands: { unit: string }[],
): 'mass' | 'volume' | 'length' | null {
  if (!cands.length) return null
  const fams = cands.map((x) => familyForUnit(x.unit)?.family ?? null)
  const f0 = fams[0]
  if (!f0 || !fams.every((f) => f === f0)) return null
  return f0
}

/** Smallest scale first (e.g. mm before m) for readable “mm → m” summaries. */
export function sortUnitsByScale(units: string[]): string[] {
  return [...units].sort((a, b) => {
    const fa = familyForUnit(a)?.factorToBase ?? Number.POSITIVE_INFINITY
    const fb = familyForUnit(b)?.factorToBase ?? Number.POSITIVE_INFINITY
    return fa - fb
  })
}

export function sumCandidatesWithUnitConversion(
  cands: WorkbenchConflict['candidates'],
): { qty: number; unit: string } | null {
  if (!cands.length) return null
  const fams = cands.map((x) => familyForUnit(x.unit))
  if (fams.some((f) => !f)) return null
  const f0 = fams[0]!
  if (!fams.every((f) => f!.family === f0.family)) return null
  let base = 0
  for (const cand of cands) {
    const f = familyForUnit(cand.unit)!
    base += cand.qty * f.factorToBase
  }
  const canonical = f0.canonical
  const div = familyForUnit(canonical)!.factorToBase
  return { qty: base / div, unit: canonical }
}
