import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useResolutionConsole } from '@/contexts/ResolutionConsoleContext'
import type { EbomGridRow } from '@/types/ebomGrid'
import {
  binaryDiff,
  buildOptions,
  buildWorkbenchConflicts,
  contextPlainText,
  recommendOption,
  type ConflictOption,
  type SeverityBucket,
  type WorkbenchConflict,
} from '@/lib/conflictWorkbenchModel'
import {
  applyConflictOption,
  applyInlineTweaksOnly,
  computeImpactLines,
  computeSingleRowTweakImpact,
  type LineTweaks,
} from '@/lib/applyConflictFix'
import { collectErpBlockReasons } from '@/lib/rowValidation'
import { deriveRunStatus } from '@/lib/deriveRunStatus'
import { rowIdsWithIssueCode } from '@/lib/issueCodeFocus'
import {
  formatResolvedSummaryLine,
  formatSkippedLine,
} from '@/lib/resolveOutcomeSummary'

const BG = 'min-h-screen bg-zinc-950 text-zinc-100'
const PANEL = 'border border-zinc-800 bg-zinc-900/80'
const BTN =
  'rounded-md px-3 py-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40'
const BTN_PRIMARY = `${BTN} bg-amber-500 text-zinc-950 hover:bg-amber-400`
const BTN_GHOST = `${BTN} border border-zinc-700 text-zinc-200 hover:bg-zinc-800`

function loadIgnored(token: string): Set<string> {
  try {
    const raw = sessionStorage.getItem(`resolve-ignore-${token}`)
    if (!raw) return new Set()
    return new Set(JSON.parse(raw) as string[])
  } catch {
    return new Set()
  }
}

function saveIgnored(token: string, s: Set<string>) {
  try {
    sessionStorage.setItem(`resolve-ignore-${token}`, JSON.stringify([...s]))
  } catch {
    /* ignore */
  }
}

type FieldKey = 'description' | 'qty' | 'unit' | 'parent' | 'category'

const FIELDS: { key: FieldKey; label: string }[] = [
  { key: 'description', label: 'Description' },
  { key: 'qty', label: 'Qty' },
  { key: 'unit', label: 'Unit' },
  { key: 'parent', label: 'Parent' },
  { key: 'category', label: 'Category' },
]

function columnMatches(cands: WorkbenchConflict['candidates'], field: FieldKey): boolean {
  const vals = cands.map((c) => String((c as Record<string, string | number>)[field] ?? ''))
  return new Set(vals).size <= 1
}

function RawRowsTable({
  conflict,
  rows,
}: {
  conflict: WorkbenchConflict
  rows: EbomGridRow[]
}) {
  const cands =
    conflict.candidates.length > 0
      ? conflict.candidates
      : rows
          .filter((r) => conflict.matchedRowIds.includes(r.rowId))
          .map((r) => ({
            description: r.description,
            qty: r.qty,
            unit: r.unit,
            parent: r.parent?.trim() ? r.parent : '—',
            category: r.category?.trim() ? r.category : '—',
          }))
  if (cands.length === 0) {
    return <p className="text-xs text-zinc-500">No rows linked yet.</p>
  }
  return (
    <div className="max-h-44 overflow-auto rounded-md border border-zinc-800">
      <table className="w-full border-collapse text-left text-[11px]">
        <thead>
          <tr className="border-b border-zinc-800 bg-zinc-950 text-[10px] uppercase tracking-wide text-zinc-500">
            {FIELDS.map((f) => (
              <th key={f.key} className="px-2 py-1.5 font-medium">
                {f.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {cands.map((row, ri) => (
            <tr key={ri} className="border-b border-zinc-800/80">
              {FIELDS.map((f) => {
                const v = (row as Record<string, string | number>)[f.key]
                const match = columnMatches(cands, f.key)
                return (
                  <td
                    key={f.key}
                    className={`px-2 py-1.5 ${
                      match
                        ? 'bg-emerald-950/40 text-emerald-100'
                        : 'bg-red-950/35 text-red-100'
                    }`}
                  >
                    {String(v ?? '—')}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function groupLabel(b: SeverityBucket): string {
  if (b === 'HIGH') return 'Blocking ERP'
  if (b === 'MEDIUM') return 'Review'
  return 'Low priority'
}

function YesNo({ v }: { v: boolean }) {
  return (
    <span className={v ? 'font-semibold text-emerald-400' : 'font-semibold text-amber-400'}>
      {v ? 'YES' : 'NO'}
    </span>
  )
}

type Outcome = {
  /** Batch-style heading, e.g. "Auto-resolved (4):" */
  impactTitle?: string
  impact: string[]
  skippedTitle?: string
  skipped?: string[]
  /** Hint that Undo on the line sheet reverses grid changes */
  showUndoHint?: boolean
  trust: 'aligned' | 'override'
  recConfidence: 'HIGH' | 'MEDIUM' | 'LOW'
}

export function ConflictWorkbench({ token }: { token: string }) {
  const navigate = useNavigate()
  const { rows, setRows, conversion, rowIssueMap } = useResolutionConsole()
  const [ignored, setIgnored] = useState(() => loadIgnored(token))
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [optionIdx, setOptionIdx] = useState(0)
  const [auditOpen, setAuditOpen] = useState(false)
  const [erpDetail, setErpDetail] = useState(false)
  const [pendingWarning, setPendingWarning] = useState<string | null>(null)
  const [lastOutcome, setLastOutcome] = useState<Outcome | null>(null)
  const [bulkModal, setBulkModal] = useState<{
    title: string
    body: string
    onConfirm: () => void
  } | null>(null)
  const [tweakParent, setTweakParent] = useState('')
  const [tweakQty, setTweakQty] = useState('')
  const [tweakDesc, setTweakDesc] = useState('')
  const [peakOpen, setPeakOpen] = useState(0)

  const tweaks: LineTweaks = useMemo(
    () => ({ parent: tweakParent, qty: tweakQty, description: tweakDesc }),
    [tweakParent, tweakQty, tweakDesc],
  )

  const allConflicts = useMemo(
    () => buildWorkbenchConflicts(conversion, rows),
    [conversion, rows],
  )

  useEffect(() => {
    setPeakOpen((p) => Math.max(p, allConflicts.length))
  }, [allConflicts.length])

  const visible = useMemo(
    () => allConflicts.filter((c) => !ignored.has(c.id)),
    [allConflicts, ignored],
  )

  const flatQueue = useMemo(() => {
    const out: WorkbenchConflict[] = []
    for (const b of ['HIGH', 'MEDIUM', 'LOW'] as const) {
      for (const c of visible) {
        if (c.bucket === b) out.push(c)
      }
    }
    return out
  }, [visible])

  const grouped = useMemo(() => {
    const order: SeverityBucket[] = ['HIGH', 'MEDIUM', 'LOW']
    const m = new Map<SeverityBucket, WorkbenchConflict[]>()
    for (const b of order) m.set(b, [])
    for (const c of visible) {
      m.get(c.bucket)!.push(c)
    }
    return m
  }, [visible])

  useEffect(() => {
    if (!selectedId && visible.length) setSelectedId(visible[0].id)
    if (selectedId && !visible.some((c) => c.id === selectedId)) {
      setSelectedId(visible[0]?.id ?? null)
    }
  }, [visible, selectedId])

  const selected = visible.find((c) => c.id === selectedId) ?? null

  useEffect(() => {
    if (!selected) return
    const id = selected.matchedRowIds[0]
    const row = id ? rows.find((r) => r.rowId === id) : undefined
    if (row) {
      setTweakParent(row.parent ?? '')
      setTweakQty(String(row.qty ?? ''))
      setTweakDesc(row.description ?? '')
    } else if (selected.candidates[0]) {
      const c0 = selected.candidates[0]
      setTweakParent(c0.parent === '—' ? '' : c0.parent)
      setTweakQty(String(c0.qty ?? ''))
      setTweakDesc(c0.description ?? '')
    }
  }, [selected?.id, rows, selected])

  const options = useMemo(
    () => (selected ? buildOptions(selected) : []),
    [selected],
  )
  const rec = useMemo(
    () => (selected ? recommendOption(selected, options) : null),
    [selected, options],
  )

  useEffect(() => {
    if (rec && options.length) {
      const clamped = Math.min(rec.optionIndex, options.length - 1)
      setOptionIdx(Math.max(0, clamped))
    } else setOptionIdx(0)
  }, [selected?.id, rec, options])

  const advanceAfter = useCallback(() => {
    const idx = flatQueue.findIndex((c) => c.id === selectedId)
    const next = flatQueue[idx + 1]
    setSelectedId(next?.id ?? null)
    setOptionIdx(0)
  }, [flatQueue, selectedId])

  const previewLines = useMemo(() => {
    if (!selected || !options[optionIdx]) return null
    const opt = options[optionIdx]
    if (opt.action === 'skip_kind') return null
    if (opt.action === 'tweaks_only') {
      const id = selected.matchedRowIds[0]
      if (!id) return null
      const after = applyInlineTweaksOnly(rows, selected, tweaks)
      return computeSingleRowTweakImpact(rows, after, id)
    }
    if (opt.action === 'custom') return null
    const { rows: sim } = applyConflictOption(rows, selected, opt, tweaks)
    return computeImpactLines(rows, sim, selected, opt)
  }, [selected, options, optionIdx, rows, tweaks])

  const applyOption = useCallback(
    (opt: ConflictOption) => {
      if (!selected || !rec) return
      if (opt.action === 'skip_kind') return
      if (opt.action === 'tweaks_only') {
        const id = selected.matchedRowIds[0]
        if (!id) return
        const next = applyInlineTweaksOnly(rows, selected, tweaks)
        const impact = computeSingleRowTweakImpact(rows, next, id)
        setRows(next)
        setLastOutcome({
          impact,
          showUndoHint: true,
          trust: optionIdx === rec.optionIndex ? 'aligned' : 'override',
          recConfidence: rec.confidence,
        })
        advanceAfter()
        return
      }
      const { rows: next, warning } = applyConflictOption(rows, selected, opt, tweaks)
      if (warning) {
        setPendingWarning(warning)
        if (!window.confirm(`${warning}\n\nApply anyway?`)) {
          setPendingWarning(null)
          return
        }
      }
      setPendingWarning(null)
      const detail = computeImpactLines(rows, next, selected, opt)
      const aligned = optionIdx === rec.optionIndex
      const summary = formatResolvedSummaryLine({
        conflict: selected,
        option: opt,
        numericScore: rec.numericScore,
        alignedWithRecommendation: aligned,
      })
      setRows(next)
      setLastOutcome({
        impact: [summary, ...detail],
        showUndoHint: true,
        trust: aligned ? 'aligned' : 'override',
        recConfidence: rec.confidence,
      })
      advanceAfter()
    },
    [selected, rec, rows, setRows, advanceAfter, optionIdx, tweaks],
  )

  const onApply = useCallback(() => {
    const opt = options[optionIdx]
    if (opt) applyOption(opt)
  }, [options, optionIdx, applyOption])

  const onSkip = useCallback(() => advanceAfter(), [advanceAfter])

  const onIgnore = useCallback(() => {
    if (!selected) return
    if (
      !window.confirm(
        'Hide from this queue. Ignoring does not fix data — ERP can still fail for other checks. Continue?',
      )
    )
      return
    const n = new Set(ignored).add(selected.id)
    setIgnored(n)
    saveIgnored(token, n)
    advanceAfter()
  }, [selected, ignored, token, advanceAfter])

  const typingTarget = (t: EventTarget | null) => {
    const el = t as HTMLElement
    return el?.closest?.('[data-kbd-off="true"]')
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingTarget(e.target)) return
      const n = Number.parseInt(e.key, 10)
      if (n >= 1 && n <= options.length) {
        e.preventDefault()
        setOptionIdx(n - 1)
      }
      if (e.key === 'Enter' && selected) {
        e.preventDefault()
        onApply()
      }
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        const i = flatQueue.findIndex((c) => c.id === selectedId)
        const nxt = flatQueue[Math.min(flatQueue.length - 1, i + 1)]
        if (nxt) setSelectedId(nxt.id)
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        const i = flatQueue.findIndex((c) => c.id === selectedId)
        const prv = flatQueue[Math.max(0, i - 1)]
        if (prv) setSelectedId(prv.id)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [options.length, selected, onApply, flatQueue, selectedId])

  const highLeft = grouped.get('HIGH')?.length ?? 0
  const erpReasons = useMemo(
    () => collectErpBlockReasons(rowIssueMap, conversion),
    [rowIssueMap, conversion],
  )
  const canBatch95 = useMemo(
    () =>
      visible.some((c) => {
        if (c.kind !== 'normalization') return false
        const o = buildOptions(c)
        return recommendOption(c, o).numericScore >= 0.95
      }),
    [visible],
  )
  const runOk = deriveRunStatus(conversion) === 'SUCCESS' && erpReasons.length === 0
  const cleared = Math.max(0, peakOpen - visible.length)

  const runBulkSimilar = useCallback(() => {
    if (!selected) return
    const sim = visible.filter((c) => c.reasonKey === selected.reasonKey && c.kind === 'normalization')
    if (sim.length < 2) return
    const lines: string[] = []
    const skipReasons = new Map<string, string>()
    let cur = rows
    for (const c of sim) {
      const opts = buildOptions(c)
      const r = recommendOption(c, opts)
      const opt = opts[r.optionIndex]
      const code = c.itemCode.trim() || '—'
      if (!opt || opt.action === 'custom' || opt.action === 'tweaks_only' || opt.action === 'skip_kind') {
        skipReasons.set(c.id, `${code} → could not apply in batch [Requires attention]`)
        continue
      }
      const tw: LineTweaks = { parent: '', qty: '', description: '' }
      const { rows: nxt, warning } = applyConflictOption(cur, c, opt, tw)
      if (warning && !window.confirm(`${c.itemCode}: ${warning}\nContinue batch?`)) {
        skipReasons.set(c.id, `${code} → not applied (stopped at confirm) [Requires attention]`)
        continue
      }
      lines.push(
        formatResolvedSummaryLine({
          conflict: c,
          option: opt,
          numericScore: r.numericScore,
          alignedWithRecommendation: true,
        }),
      )
      cur = nxt
    }
    const skipped = [...skipReasons.values()]
    setRows(cur)
    setLastOutcome({
      impactTitle: lines.length ? `Auto-resolved (${lines.length}):` : undefined,
      impact: lines.length ? lines : ['No changes applied (all skipped or blocked)'],
      skippedTitle: skipped.length ? `Skipped (${skipped.length}):` : undefined,
      skipped: skipped.length ? skipped : undefined,
      showUndoHint: true,
      trust: 'aligned',
      recConfidence: 'HIGH',
    })
  }, [selected, visible, rows, setRows])

  const bulkSimilar = useCallback(() => {
    if (!selected) return
    const sim = visible.filter((c) => c.reasonKey === selected.reasonKey && c.kind === 'normalization')
    if (sim.length < 2) return
    setBulkModal({
      title: 'Resolve all similar',
      body: `This will apply the current recommended choice to ${sim.length} clashes with the same issue type.\n\nAffected part numbers:\n${sim.map((c) => `· ${c.itemCode}`).join('\n')}`,
      onConfirm: () => {
        runBulkSimilar()
        setBulkModal(null)
      },
    })
  }, [selected, visible, runBulkSimilar])

  const runBulkAutoHigh = useCallback(() => {
    const targets = visible.filter((c) => {
      if (c.kind !== 'normalization') return false
      const o = buildOptions(c)
      const r = recommendOption(c, o)
      return r.numericScore >= 0.95
    })
    if (!targets.length) return
    const skipped: string[] = []
    for (const c of visible) {
      if (c.kind !== 'normalization') continue
      const o = buildOptions(c)
      const r = recommendOption(c, o)
      if (r.numericScore < 0.95) skipped.push(formatSkippedLine(c))
    }
    const lines: string[] = []
    let cur = rows
    for (const c of targets) {
      const opts = buildOptions(c)
      const r = recommendOption(c, opts)
      const opt = opts[r.optionIndex]
      const code = c.itemCode.trim() || '—'
      if (!opt || opt.action === 'custom' || opt.action === 'tweaks_only' || opt.action === 'skip_kind') {
        skipped.push(`${code} → could not auto-apply [Requires attention]`)
        continue
      }
      const tw: LineTweaks = { parent: '', qty: '', description: '' }
      const { rows: nxt, warning } = applyConflictOption(cur, c, opt, tw)
      if (warning && !window.confirm(`${c.itemCode}: ${warning}\nContinue?`)) {
        skipped.push(`${code} → not applied (stopped at confirm) [Requires attention]`)
        continue
      }
      lines.push(
        formatResolvedSummaryLine({
          conflict: c,
          option: opt,
          numericScore: r.numericScore,
          alignedWithRecommendation: true,
        }),
      )
      cur = nxt
    }
    setRows(cur)
    setLastOutcome({
      impactTitle: lines.length ? `Auto-resolved (${lines.length}):` : undefined,
      impact: lines.length ? lines : ['No changes applied (all skipped or blocked)'],
      skippedTitle: skipped.length ? `Skipped (${skipped.length}):` : undefined,
      skipped: skipped.length ? skipped : undefined,
      showUndoHint: true,
      trust: 'aligned',
      recConfidence: 'HIGH',
    })
  }, [visible, rows, setRows])

  const bulkAutoHigh = useCallback(() => {
    const targets = visible.filter((c) => {
      if (c.kind !== 'normalization') return false
      const o = buildOptions(c)
      const r = recommendOption(c, o)
      return r.numericScore >= 0.95
    })
    if (!targets.length) return
    setBulkModal({
      title: 'Resolve all ≥95% confidence',
      body: `Applies the recommended option for ${targets.length} clash(es) scored at 95% or higher (e.g. canonical unit conversion, clear split recommendations).\n\nParts:\n${targets.map((c) => `· ${c.itemCode}`).join('\n')}`,
      onConfirm: () => {
        runBulkAutoHigh()
        setBulkModal(null)
      },
    })
  }, [visible, runBulkAutoHigh])

  const ctx = selected ? contextPlainText(selected) : null
  const bin = selected ? binaryDiff(selected) : null

  return (
    <div className={BG}>
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-4 py-3">
        <div>
          <h1 className="font-display text-sm font-semibold tracking-tight text-zinc-100">
            Conflict desk
          </h1>
          <p className="text-[11px] text-zinc-500">
            ↑↓ queue · 1–5 pick · Enter applies (recommended is pre-selected)
          </p>
          <p className="mt-1 font-mono text-xs text-amber-200/90">
            Progress {cleared}/{Math.max(peakOpen, cleared + visible.length)} · Open {visible.length} · HIGH{' '}
            {highLeft}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={BTN_GHOST}
            onClick={bulkSimilar}
            disabled={
              !selected ||
              selected.kind !== 'normalization' ||
              visible.filter((c) => c.reasonKey === selected.reasonKey).length < 2
            }
          >
            Resolve all similar
          </button>
          <button type="button" className={BTN_GHOST} onClick={bulkAutoHigh} disabled={!canBatch95}>
            Resolve all ≥95% confidence
          </button>
          <button type="button" className={BTN_GHOST} onClick={() => navigate('/mbom')}>
            Full line sheet
          </button>
        </div>
      </header>

      {bulkModal ? (
        <div
          className="fixed inset-0 z-[120] flex items-center justify-center bg-black/60 p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="max-w-lg rounded-xl border border-zinc-700 bg-zinc-900 p-5 shadow-2xl">
            <h2 className="font-display text-sm font-semibold text-zinc-100">{bulkModal.title}</h2>
            <pre className="mt-3 max-h-48 overflow-auto whitespace-pre-wrap font-sans text-xs text-zinc-300">
              {bulkModal.body}
            </pre>
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" className={BTN_GHOST} onClick={() => setBulkModal(null)}>
                Cancel
              </button>
              <button type="button" className={BTN_PRIMARY} onClick={() => bulkModal.onConfirm()}>
                Confirm
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <div className="grid h-[calc(100vh-52px-48px-36px)] grid-cols-[minmax(220px,280px)_1fr_minmax(240px,300px)] gap-0 overflow-hidden">
        <aside className={`${PANEL} flex flex-col overflow-hidden border-r-0`}>
          <div className="border-b border-zinc-800 px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            Queue
          </div>
          <div className="flex-1 overflow-y-auto px-2 py-2">
            {(['HIGH', 'MEDIUM', 'LOW'] as const).map((bucket) => {
              const list = grouped.get(bucket) ?? []
              if (!list.length) return null
              return (
                <div key={bucket} className="mb-4">
                  <p className="mb-1.5 px-1 text-[10px] font-bold uppercase tracking-wide text-zinc-500">
                    {bucket === 'HIGH' ? '🔴' : bucket === 'MEDIUM' ? '🟡' : '🔵'} {groupLabel(bucket)}
                  </p>
                  <ul className="space-y-0.5">
                    {list.map((c) => (
                      <li key={c.id}>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedId(c.id)
                            setOptionIdx(0)
                          }}
                          className={`w-full rounded-md px-2 py-1.5 text-left text-xs transition-colors ${
                            c.id === selectedId
                              ? 'bg-amber-500/20 text-amber-100 ring-1 ring-amber-500/50'
                              : 'text-zinc-300 hover:bg-zinc-800'
                          }`}
                        >
                          <span className="font-mono font-semibold">{c.itemCode}</span>
                          <span className="text-zinc-500"> — </span>
                          <span className="text-zinc-400">{c.shortLabel}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )
            })}
            {!visible.length ? (
              <p className="px-2 text-xs text-zinc-500">No open clashes. You’re clear.</p>
            ) : null}
          </div>
        </aside>

        <main className={`${PANEL} flex min-h-0 flex-col overflow-hidden border-x border-zinc-800`}>
          {!selected ? (
            <div className="flex flex-1 items-center justify-center text-sm text-zinc-500">
              Select a clash or upload new data.
            </div>
          ) : (
            <>
              <div className="shrink-0 border-b border-zinc-800 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-lg font-bold text-zinc-50">{selected.itemCode}</span>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-bold uppercase ${
                      selected.bucket === 'HIGH'
                        ? 'bg-red-950 text-red-300'
                        : selected.bucket === 'MEDIUM'
                          ? 'bg-amber-950 text-amber-200'
                          : 'bg-sky-950 text-sky-200'
                    }`}
                  >
                    {selected.bucket === 'HIGH' ? 'Blocking' : selected.bucket === 'MEDIUM' ? 'Review' : 'Low'}
                  </span>
                </div>
                <p className="mt-2 text-sm text-zinc-300">{selected.summaryLine}</p>
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
                {lastOutcome ? (
                  <div className="mb-4 rounded-lg border border-zinc-700 bg-zinc-950/80 px-3 py-2 text-xs">
                    <p className="font-semibold text-zinc-200">Last result</p>
                    {lastOutcome.impactTitle ? (
                      <p className="mt-2 font-mono text-[11px] font-semibold tracking-tight text-zinc-200">
                        {lastOutcome.impactTitle}
                      </p>
                    ) : null}
                    <ul
                      className={`mt-1 text-[11px] ${
                        lastOutcome.impactTitle
                          ? 'list-none space-y-1 pl-0 font-mono leading-relaxed text-zinc-300'
                          : 'list-inside list-disc text-zinc-400'
                      }`}
                    >
                      {lastOutcome.impact.map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                    {lastOutcome.skippedTitle && lastOutcome.skipped?.length ? (
                      <>
                        <p className="mt-3 font-mono text-[11px] font-semibold tracking-tight text-amber-200/90">
                          {lastOutcome.skippedTitle}
                        </p>
                        <ul className="mt-1 list-none space-y-1 pl-0 font-mono text-[11px] leading-relaxed text-amber-200/75">
                          {lastOutcome.skipped.map((line, i) => (
                            <li key={i}>{line}</li>
                          ))}
                        </ul>
                      </>
                    ) : null}
                    <p className="mt-2 text-[11px] text-zinc-500">
                      {lastOutcome.trust === 'aligned' ? (
                        <span className="text-emerald-400">✔ Applied · matched recommendation ({lastOutcome.recConfidence})</span>
                      ) : (
                        <span className="text-amber-400">⚠ You chose differently than the recommendation ({lastOutcome.recConfidence})</span>
                      )}
                    </p>
                    {lastOutcome.showUndoHint ? (
                      <p className="mt-2 border-t border-zinc-700/80 pt-2 text-[11px] text-zinc-400">
                        Undo available
                      </p>
                    ) : null}
                  </div>
                ) : null}

                {rec ? (
                  <div className="mb-4 rounded-lg border-2 border-amber-500/70 bg-amber-500/15 px-4 py-3">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-amber-200">
                      Recommended — auto-selected · Enter to accept
                    </p>
                    <p className="mt-1 text-base font-semibold text-amber-50">★ {rec.label}</p>
                    <p className="mt-0.5 text-xs text-amber-200/80">
                      Band: {rec.confidence} · Model score: {(rec.numericScore * 100).toFixed(0)}%
                    </p>
                  </div>
                ) : null}

                <p className="mb-2 text-[10px] font-semibold uppercase tracking-wide text-zinc-500">
                  Which answer is right?
                </p>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
                  {options.map((opt, i) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setOptionIdx(i)}
                      className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
                        i === optionIdx
                          ? 'border-amber-500 bg-amber-500/10 ring-2 ring-amber-500/70'
                          : 'border-zinc-700 bg-zinc-950/60 hover:border-zinc-600'
                      }`}
                    >
                      <span className="text-[10px] font-bold text-zinc-500">{i + 1}</span>
                      <p className="mt-0.5 text-sm font-semibold text-zinc-100">{opt.title}</p>
                      <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-zinc-400">
                        {opt.detail}
                      </p>
                    </button>
                  ))}
                </div>

                <div
                  className="mt-5 rounded-lg border border-zinc-700 bg-zinc-950/50 px-3 py-2"
                  data-kbd-off="true"
                >
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-zinc-500">
                    Fine-tune (optional)
                  </p>
                  <p className="mb-2 text-[11px] text-zinc-500">
                    Parent, qty, description — applied with your choice above (or alone for “use my values”).
                  </p>
                  <div className="grid gap-2 sm:grid-cols-3">
                    <label className="block text-[10px] text-zinc-500">
                      Parent
                      <input
                        className="mt-0.5 w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 font-mono text-xs text-zinc-100"
                        value={tweakParent}
                        onChange={(e) => setTweakParent(e.target.value)}
                      />
                    </label>
                    <label className="block text-[10px] text-zinc-500">
                      Qty
                      <input
                        className="mt-0.5 w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 font-mono text-xs text-zinc-100"
                        value={tweakQty}
                        onChange={(e) => setTweakQty(e.target.value)}
                      />
                    </label>
                    <label className="block text-[10px] text-zinc-500 sm:col-span-3">
                      Description
                      <input
                        className="mt-0.5 w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-zinc-100"
                        value={tweakDesc}
                        onChange={(e) => setTweakDesc(e.target.value)}
                      />
                    </label>
                  </div>
                </div>

                {previewLines?.length ? (
                  <div className="mt-4 rounded-md border border-sky-900/50 bg-sky-950/20 px-3 py-2 text-xs">
                    <p className="font-semibold text-sky-200">What will change</p>
                    <ul className="mt-1 list-inside list-disc text-sky-100/80">
                      {previewLines.map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                <p className="mb-1 mt-5 text-[10px] font-semibold uppercase tracking-wide text-zinc-500">
                  Lines involved
                </p>
                <p className="mb-2 text-[11px] text-zinc-500">
                  <span className="text-emerald-400/90">Green</span> = same ·{' '}
                  <span className="text-red-400/90">Red</span> = differs
                </p>
                <RawRowsTable conflict={selected} rows={rows} />

                <div className="mt-5 flex flex-wrap gap-2">
                  <button type="button" className={BTN_PRIMARY} onClick={onApply}>
                    Apply fix
                  </button>
                  <button type="button" className={BTN_GHOST} onClick={onSkip}>
                    Skip
                  </button>
                  <button type="button" className={BTN_GHOST} onClick={onIgnore}>
                    Mark ignore
                  </button>
                </div>
                {pendingWarning ? (
                  <p className="mt-2 text-xs text-amber-400">⚠ {pendingWarning}</p>
                ) : null}
              </div>
            </>
          )}
        </main>

        <aside className={`${PANEL} flex flex-col overflow-hidden border-l-0`}>
          <div className="border-b border-zinc-800 px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            Context
          </div>
          <div className="flex-1 overflow-y-auto px-3 py-3 text-xs">
            {selected &&
            bin &&
            selected.kind === 'normalization' &&
            selected.candidates.length >= 2 ? (
              <div className="mb-4 rounded-md border border-zinc-800 bg-black/30 px-2 py-2">
                <p className="text-[10px] font-semibold uppercase text-zinc-500">Key difference</p>
                <ul className="mt-2 space-y-1.5 text-zinc-300">
                  <li className="flex justify-between gap-2">
                    <span>Same part number?</span> <YesNo v={bin.samePart} />
                  </li>
                  <li className="flex justify-between gap-2">
                    <span>Same type &amp; unit?</span> <YesNo v={bin.sameSpec} />
                  </li>
                  <li className="flex justify-between gap-2">
                    <span>Same parent?</span> <YesNo v={bin.sameParent} />
                  </li>
                </ul>
              </div>
            ) : null}
            {ctx ? (
              <>
                <p className="text-[10px] font-semibold uppercase text-zinc-500">What differs</p>
                <p className="mt-1 text-zinc-300">{ctx.specLine}</p>
                <p className="mt-4 text-[10px] font-semibold uppercase text-zinc-500">Why</p>
                <p className="mt-1 leading-relaxed text-zinc-400">{ctx.reasonLine}</p>
              </>
            ) : null}
            <div className="mt-6">
              <button
                type="button"
                className="flex w-full items-center justify-between rounded-md border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-left text-[11px] text-zinc-400 hover:bg-zinc-800"
                onClick={() => setAuditOpen((v) => !v)}
              >
                <span>Technical trace</span>
                <span className="text-zinc-600">{auditOpen ? '−' : '+'}</span>
              </button>
              {auditOpen && selected ? (
                <div className="mt-2 rounded bg-black/40 p-2 text-[11px] leading-relaxed text-zinc-500">
                  <p>Source: {selected.kind}</p>
                  <p>Rows compared: {selected.candidates.length || selected.matchedRowIds.length}</p>
                </div>
              ) : null}
            </div>
          </div>
        </aside>
      </div>

      <footer className="relative flex min-h-12 flex-col border-t border-zinc-800 bg-zinc-900 px-4 py-2 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            className="flex flex-wrap items-center gap-2 text-left text-zinc-200 hover:text-white"
            onClick={() => setErpDetail((v) => !v)}
          >
            {runOk ? (
              <>
                <span className="text-emerald-400">✔</span>
                <span>Ready to push</span>
              </>
            ) : (
              <>
                <span className="text-red-400">✕</span>
                <span>
                  Blocked · {highLeft} HIGH in queue
                  {erpReasons.length ? ` · ${erpReasons.length} ERP check(s)` : ''}
                </span>
              </>
            )}
          </button>
          <span className="text-[11px] text-zinc-500">
            Ignored ({ignored.size}) · does not clear ERP rules · risky if wrong
          </span>
        </div>
        {erpDetail ? (
          <div className="absolute bottom-full left-4 right-4 z-20 mb-1 rounded-md border border-zinc-700 bg-zinc-900 p-3 shadow-xl">
            <p className="text-[10px] font-semibold uppercase text-zinc-500">Blockers</p>
            <p className="mt-1 text-[10px] text-zinc-500">
              Click a code to open the line sheet, select the row(s), and highlight the fields to fix.
            </p>
            <ul className="mt-2 space-y-2 font-mono text-[11px] text-zinc-300">
              {erpReasons.map((code) => {
                const ids = rowIdsWithIssueCode(rowIssueMap, code, ['ERROR'])
                return (
                  <li key={code} className="flex flex-wrap items-center gap-2">
                    {ids.length ? (
                      <button
                        type="button"
                        className="rounded-md border border-amber-600/50 bg-amber-950/40 px-2 py-1 text-left font-semibold text-amber-100 hover:bg-amber-900/50"
                        onClick={() =>
                          navigate('/mbom', {
                            state: { lineSheetFocus: { issueCode: code, rowIds: [...new Set(ids)] } },
                          })
                        }
                      >
                        {code}
                        <span className="ml-1 font-normal text-amber-200/80">({ids.length} row)</span>
                      </button>
                    ) : (
                      <span className="rounded bg-zinc-800 px-2 py-1 text-zinc-400">{code}</span>
                    )}
                  </li>
                )
              })}
              {!erpReasons.length && !runOk ? (
                <li className="text-zinc-500">Review queue or line sheet</li>
              ) : null}
            </ul>
          </div>
        ) : null}
      </footer>
    </div>
  )
}
