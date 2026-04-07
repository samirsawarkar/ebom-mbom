import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { ConversionPayload } from '@/types/conversion'
import {
  type EbomGridRow,
  type HistoryEntry,
  type ImpactSummary,
  cloneRows,
  rowsToPayload,
} from '@/types/ebomGrid'
import { previewEbomItems } from '@/lib/api'
import { buildRowIssueMap, collectErpBlockReasons } from '@/lib/rowValidation'
import { persistWorkspace } from '@/lib/sessionWorkspace'
import {
  type LineSheetFocusPayload,
  columnsForIssueCode,
  shouldOpenNormalizeUnitsForIssue,
} from '@/lib/issueCodeFocus'

export type ConsoleCtx = {
  token: string
  rows: EbomGridRow[]
  setRows: React.Dispatch<React.SetStateAction<EbomGridRow[]>>
  updateRow: (rowId: string, patch: Partial<EbomGridRow>) => void
  conversion: ConversionPayload
  previewError: string | null
  previewBusy: boolean
  rowIssueMap: Map<string, import('@/types/ebomGrid').RowIssue[]>
  erpBlocked: boolean
  erpBlockReasons: string[]
  impact: ImpactSummary | null
  originalRows: EbomGridRow[]
  showDiff: boolean
  setShowDiff: (v: boolean) => void
  selectedIds: Set<string>
  toggleSelect: (rowId: string) => void
  selectAll: () => void
  clearSelection: () => void
  history: HistoryEntry[]
  historyIndex: number
  undo: () => void
  redo: () => void
  rollbackTo: (index: number) => void
  bulkModal: { title: string; body: string; onConfirm: () => void } | null
  openBulkModal: (title: string, body: string, onConfirm: () => void) => void
  closeBulkModal: () => void
  requestMerge: () => void
  requestSplit: () => void
  requestBulkParent: (parent: string) => void
  requestNormalizeUnits: (unit: string) => void
  requestDelete: () => void
  highlightedItemCode: string | null
  setHighlightedItemCode: (c: string | null) => void
  reparentByItemCode: (childCode: string, newParentCode: string) => void
  runPreviewNow: () => Promise<void>
  /** Highlights grid cells + optionally focuses bulk “Normalize units” on the line sheet. */
  lineSheetFocus: LineSheetFocusPayload | null
  clearLineSheetFocus: () => void
  focusLineSheetOnIssue: (rowId: string, issueCode: string) => void
  openLineSheetAtIssue: (issueCode: string, rowIds: string[]) => void
  /** Incremented when the bulk unit target should receive focus (Mbom line sheet). */
  normUnitFocusTick: number
  /**
   * Re-run conversion for current rows and store on server (no history entry).
   * Used when push fails because the server lost its in-memory snapshot.
   */
  rehydrateServerStore: () => Promise<boolean>
}

const Ctx = createContext<ConsoleCtx | null>(null)

function impactLines(
  prev: ConversionPayload | null,
  next: ConversionPayload,
  rows: EbomGridRow[],
): string[] {
  if (!prev) return []
  const lines: string[] = []
  const c0 = prev.normalization_report?.conflicts?.length ?? 0
  const c1 = next.normalization_report?.conflicts?.length ?? 0
  if (c1 < c0) lines.push(`• ${c0 - c1} normalization conflict(s) resolved`)
  if (c1 > c0) lines.push(`• ${c1 - c0} new normalization conflict(s)`)
  const r0 = prev.rejected_items?.length ?? 0
  const r1 = next.rejected_items?.length ?? 0
  if (r1 < r0) lines.push(`• ${r0 - r1} rejected row(s) cleared`)
  if (r1 > r0) lines.push(`• ${r1 - r0} new rejected row(s)`)
  const u0 = prev.mbom.summary?.unclassified_count ?? 0
  const u1 = next.mbom.summary?.unclassified_count ?? 0
  if (u1 !== u0) lines.push(`• Unclassified MBOM lines: ${u0} → ${u1}`)
  const reasons = collectErpBlockReasons(buildRowIssueMap(rows, next), next)
  lines.push(reasons.length ? `• ERP: BLOCKED (${reasons.join(', ')})` : '• ERP: READY')
  return lines
}

export function ResolutionConsoleProvider({
  token,
  initialRows,
  initialConversion,
  originalRows,
  children,
}: {
  token: string
  initialRows: EbomGridRow[]
  initialConversion: ConversionPayload
  originalRows: EbomGridRow[]
  children: ReactNode
}) {
  const [rows, setRows] = useState<EbomGridRow[]>(() => cloneRows(initialRows))
  const [conversion, setConversion] = useState<ConversionPayload>(initialConversion)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [showDiff, setShowDiff] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())
  const [highlightedItemCode, setHighlightedItemCode] = useState<string | null>(null)
  const [lineSheetFocus, setLineSheetFocus] = useState<LineSheetFocusPayload | null>(null)
  const [normUnitFocusTick, setNormUnitFocusTick] = useState(0)
  const [bulkModal, setBulkModal] = useState<{
    title: string
    body: string
    onConfirm: () => void
  } | null>(null)
  const [histTick, setHistTick] = useState(0)

  const historyRef = useRef<HistoryEntry[]>([
    { id: 'init', label: 'Initial', ts: Date.now(), items: cloneRows(initialRows) },
  ])
  const histIdxRef = useRef(0)
  const prevConvRef = useRef<ConversionPayload | null>(initialConversion)
  const [impact, setImpact] = useState<ImpactSummary | null>(null)
  const skipDebounce = useRef(false)
  const mounted = useRef(false)

  const pushHistory = useCallback((label: string, items: EbomGridRow[]) => {
    const idx = histIdxRef.current
    let next = [
      ...historyRef.current.slice(0, idx + 1),
      { id: crypto.randomUUID(), label, ts: Date.now(), items: cloneRows(items) },
    ]
    if (next.length > 50) next = [next[0], ...next.slice(-49)]
    historyRef.current = next
    histIdxRef.current = next.length - 1
    setHistTick((x) => x + 1)
  }, [])

  const runPreview = useCallback(
    async (forRows: EbomGridRow[], recordHistory: boolean): Promise<boolean> => {
      setPreviewBusy(true)
      setPreviewError(null)
      const res = await previewEbomItems(token, rowsToPayload(forRows))
      setPreviewBusy(false)
      if (!res.ok || !res.conversion) {
        setPreviewError(res.error ?? 'Pipeline preview failed')
        return false
      }
      setImpact({ lines: impactLines(prevConvRef.current, res.conversion, forRows) })
      prevConvRef.current = res.conversion
      setConversion(res.conversion)
      persistWorkspace(token, res.conversion, forRows)
      if (recordHistory) pushHistory('Pipeline sync', forRows)
      return true
    },
    [token, pushHistory],
  )

  const runPreviewNow = useCallback(async () => {
    await runPreview(rows, true)
  }, [rows, runPreview])

  const rehydrateServerStore = useCallback(async () => {
    return runPreview(rows, false)
  }, [rows, runPreview])

  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true
      return
    }
    if (skipDebounce.current) {
      skipDebounce.current = false
      return
    }
    const tid = window.setTimeout(() => {
      void runPreview(rows, true)
    }, 100)
    return () => window.clearTimeout(tid)
  }, [rows, runPreview])

  const updateRow = useCallback((rowId: string, patch: Partial<EbomGridRow>) => {
    setRows((prev) => prev.map((r) => (r.rowId === rowId ? { ...r, ...patch } : r)))
  }, [])

  const undo = useCallback(() => {
    if (histIdxRef.current <= 0) return
    histIdxRef.current -= 1
    const items = cloneRows(historyRef.current[histIdxRef.current].items)
    skipDebounce.current = true
    setRows(items)
    void runPreview(items, false)
    setHistTick((x) => x + 1)
  }, [runPreview])

  const redo = useCallback(() => {
    if (histIdxRef.current >= historyRef.current.length - 1) return
    histIdxRef.current += 1
    const items = cloneRows(historyRef.current[histIdxRef.current].items)
    skipDebounce.current = true
    setRows(items)
    void runPreview(items, false)
    setHistTick((x) => x + 1)
  }, [runPreview])

  const rollbackTo = useCallback(
    (index: number) => {
      if (index < 0 || index >= historyRef.current.length) return
      const label = historyRef.current[index].label
      if (
        !window.confirm(
          `Rollback to "${label}" (${index + 1}/${historyRef.current.length})? This discards later versions in the current branch.`,
        )
      )
        return
      histIdxRef.current = index
      const items = cloneRows(historyRef.current[index].items)
      skipDebounce.current = true
      setRows(items)
      void runPreview(items, false)
      setHistTick((x) => x + 1)
    },
    [runPreview],
  )

  const toggleSelect = useCallback((rowId: string) => {
    setSelectedIds((s) => {
      const n = new Set(s)
      if (n.has(rowId)) n.delete(rowId)
      else n.add(rowId)
      return n
    })
  }, [])

  const selectAll = useCallback(() => {
    setRows((r) => {
      setSelectedIds(new Set(r.map((x) => x.rowId)))
      return r
    })
  }, [])

  const clearSelection = useCallback(() => setSelectedIds(new Set()), [])

  const clearLineSheetFocus = useCallback(() => setLineSheetFocus(null), [])

  const openLineSheetAtIssue = useCallback(
    (issueCode: string, rowIds: string[]) => {
      const uniq = [...new Set(rowIds)].filter(Boolean)
      if (!uniq.length) return
      setSelectedIds(new Set(uniq))
      const row = rows.find((r) => r.rowId === uniq[0])
      const code = row?.item_code.trim()
      setHighlightedItemCode(code ? code : null)
      const nu = shouldOpenNormalizeUnitsForIssue(issueCode)
      setLineSheetFocus({
        rowIds: uniq,
        columns: columnsForIssueCode(issueCode),
        openNormalizeToolbar: nu,
      })
      if (nu) setNormUnitFocusTick((t) => t + 1)
    },
    [rows],
  )

  const focusLineSheetOnIssue = useCallback(
    (rowId: string, issueCode: string) => {
      openLineSheetAtIssue(issueCode, [rowId])
    },
    [openLineSheetAtIssue],
  )

  const openBulkModal = useCallback(
    (title: string, body: string, onConfirm: () => void) => {
      setBulkModal({ title, body, onConfirm })
    },
    [],
  )

  const closeBulkModal = useCallback(() => setBulkModal(null), [])

  const requestMerge = useCallback(() => {
    const sel = rows.filter((r) => selectedIds.has(r.rowId))
    if (sel.length < 2) return
    const codes = new Set(sel.map((r) => r.item_code.trim()))
    if (codes.size !== 1) {
      openBulkModal(
        'Merge blocked',
        'All selected rows must have the same item_code.',
        () => setBulkModal(null),
      )
      return
    }
    if (!sel.every((r) => r.unit === sel[0].unit)) {
      openBulkModal(
        'Merge blocked',
        'All selected rows must use the same unit.',
        () => setBulkModal(null),
      )
      return
    }
    const sum = sel.reduce((a, r) => a + r.qty, 0)
    const desc = sel.map((r) => r.description).join(' | ')
    openBulkModal(
      'Merge selected rows',
      `Affected: ${sel.length} row(s)\nitem_code: ${sel[0].item_code}\nResulting qty: ${sum} ${sel[0].unit}\nDescription: combined (max 500 chars).`,
      () => {
        const keepId = sel[0].rowId
        const drop = new Set(sel.slice(1).map((s) => s.rowId))
        const merged: EbomGridRow = {
          ...sel[0],
          qty: sum,
          description: desc.slice(0, 500),
        }
        const next = rows
          .filter((r) => !drop.has(r.rowId))
          .map((r) => (r.rowId === keepId ? merged : r))
        setRows(next)
        pushHistory('Bulk merge', next)
        clearSelection()
        setBulkModal(null)
      },
    )
  }, [rows, selectedIds, openBulkModal, clearSelection, pushHistory])

  const requestSplit = useCallback(() => {
    const sel = rows.filter((r) => selectedIds.has(r.rowId))
    if (!sel.length) return
    openBulkModal(
      'Split selected rows',
      `Each of ${sel.length} selected row(s) becomes two rows with split quantity (half each, second row new id).`,
      () => {
        const next: EbomGridRow[] = []
        for (const r of rows) {
          if (!selectedIds.has(r.rowId)) {
            next.push(r)
            continue
          }
          const half = Math.round((r.qty / 2) * 1e6) / 1e6
          const rest = Math.round((r.qty - half) * 1e6) / 1e6
          next.push({ ...r, qty: half })
          next.push({
            ...r,
            rowId: crypto.randomUUID(),
            qty: rest,
          })
        }
        setRows(next)
        pushHistory('Bulk split', next)
        clearSelection()
        setBulkModal(null)
      },
    )
  }, [rows, selectedIds, openBulkModal, clearSelection, pushHistory])

  const requestBulkParent = useCallback(
    (parent: string) => {
      const sel = rows.filter((r) => selectedIds.has(r.rowId))
      if (!sel.length) return
      const p = parent.trim()
      openBulkModal(
        'Change parent (bulk)',
        `Affected: ${sel.length} row(s)\nNew parent: ${p || '(root)'}\nConflicts: validate after apply (orphan if code missing).`,
        () => {
          const next = rows.map((r) =>
            selectedIds.has(r.rowId) ? { ...r, parent: p } : r,
          )
          setRows(next)
          pushHistory('Bulk parent', next)
          clearSelection()
          setBulkModal(null)
        },
      )
    },
    [rows, selectedIds, openBulkModal, clearSelection, pushHistory],
  )

  const requestNormalizeUnits = useCallback(
    (unit: string) => {
      const sel = rows.filter((r) => selectedIds.has(r.rowId))
      if (!sel.length) return
      const u = unit.trim() || 'pcs'
      openBulkModal(
        'Normalize units',
        `Affected: ${sel.length} row(s)\nUnit → ${u}\nPipeline will re-check unit_mismatch / conflicts.`,
        () => {
          const next = rows.map((r) =>
            selectedIds.has(r.rowId) ? { ...r, unit: u } : r,
          )
          setRows(next)
          pushHistory('Normalize units', next)
          clearSelection()
          setBulkModal(null)
        },
      )
    },
    [rows, selectedIds, openBulkModal, clearSelection, pushHistory],
  )

  const requestDelete = useCallback(() => {
    if (!selectedIds.size) return
    openBulkModal(
      'Delete rows',
      `Remove ${selectedIds.size} row(s). This cannot be undone except via Undo / Rollback.`,
      () => {
        const next = rows.filter((r) => !selectedIds.has(r.rowId))
        setRows(next)
        pushHistory('Delete rows', next)
        clearSelection()
        setBulkModal(null)
      },
    )
  }, [rows, selectedIds, openBulkModal, clearSelection, pushHistory])

  const reparentByItemCode = useCallback(
    (childCode: string, newParentCode: string) => {
      const c = childCode.trim()
      const p = newParentCode.trim()
      if (!c || c === p) return
      const affected = rows.filter((r) => r.item_code.trim() === c)
      if (!affected.length) return
      if (
        !window.confirm(
          `Set parent for all rows with item_code "${c}" to "${p || '(root)'}"? (${affected.length} row(s))`,
        )
      )
        return
      const next = rows.map((r) =>
        r.item_code.trim() === c ? { ...r, parent: p } : r,
      )
      setRows(next)
      pushHistory('Tree reparent', next)
    },
    [rows, pushHistory],
  )

  const rowIssueMap = useMemo(
    () => buildRowIssueMap(rows, conversion),
    [rows, conversion],
  )

  const erpBlockReasons = useMemo(
    () => collectErpBlockReasons(rowIssueMap, conversion),
    [rowIssueMap, conversion],
  )

  const erpBlocked = erpBlockReasons.length > 0

  const history = historyRef.current
  const historyIndex = histIdxRef.current

  const value = useMemo<ConsoleCtx>(
    () => ({
      token,
      rows,
      setRows,
      updateRow,
      conversion,
      previewError,
      previewBusy,
      rowIssueMap,
      erpBlocked,
      erpBlockReasons,
      impact,
      originalRows,
      showDiff,
      setShowDiff,
      selectedIds,
      toggleSelect,
      selectAll,
      clearSelection,
      history,
      historyIndex,
      undo,
      redo,
      rollbackTo,
      bulkModal,
      openBulkModal,
      closeBulkModal,
      requestMerge,
      requestSplit,
      requestBulkParent,
      requestNormalizeUnits,
      requestDelete,
      highlightedItemCode,
      setHighlightedItemCode,
      reparentByItemCode,
      runPreviewNow,
      lineSheetFocus,
      clearLineSheetFocus,
      focusLineSheetOnIssue,
      openLineSheetAtIssue,
      normUnitFocusTick,
      rehydrateServerStore,
    }),
    [
      token,
      rows,
      setRows,
      updateRow,
      conversion,
      previewError,
      previewBusy,
      rowIssueMap,
      erpBlocked,
      erpBlockReasons,
      impact,
      originalRows,
      showDiff,
      selectedIds,
      toggleSelect,
      selectAll,
      clearSelection,
      history,
      historyIndex,
      undo,
      redo,
      rollbackTo,
      bulkModal,
      openBulkModal,
      closeBulkModal,
      requestMerge,
      requestSplit,
      requestBulkParent,
      requestNormalizeUnits,
      requestDelete,
      highlightedItemCode,
      reparentByItemCode,
      runPreviewNow,
      lineSheetFocus,
      clearLineSheetFocus,
      focusLineSheetOnIssue,
      openLineSheetAtIssue,
      normUnitFocusTick,
      rehydrateServerStore,
      histTick,
    ],
  )

  return (
    <Ctx.Provider value={value}>
      {children}
      {bulkModal ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/40 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="bulk-modal-title"
        >
          <div className="max-h-[90vh] w-full max-w-lg overflow-auto rounded-xl border border-zinc-200 bg-white p-5 shadow-xl dark:border-zinc-700 dark:bg-zinc-900">
            <h3
              id="bulk-modal-title"
              className="font-display text-sm font-semibold text-zinc-900 dark:text-zinc-50"
            >
              {bulkModal.title}
            </h3>
            <pre className="mt-3 whitespace-pre-wrap font-mono text-xs text-zinc-700 dark:text-zinc-300">
              {bulkModal.body}
            </pre>
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                className="rounded-lg border border-zinc-200 px-4 py-2 text-sm font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
                onClick={closeBulkModal}
              >
                Cancel
              </button>
              <button
                type="button"
                className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-800 dark:bg-teal-600"
                onClick={() => bulkModal.onConfirm()}
              >
                Confirm
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </Ctx.Provider>
  )
}

export function useResolutionConsole(): ConsoleCtx {
  const v = useContext(Ctx)
  if (!v) throw new Error('useResolutionConsole outside provider')
  return v
}
