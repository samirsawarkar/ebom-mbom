import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { PanelBottomOpen, PanelBottomClose, Columns2 } from 'lucide-react'
import { AppShell } from '@/layouts/AppShell'
import { TopBar } from '@/components/shell/TopBar'
import { SummaryCards } from '@/components/dashboard/SummaryCards'
import { MBOMTreeView } from '@/components/mbom/MBOMTreeView'
import { ItemDetailsPanel } from '@/components/details/ItemDetailsPanel'
import { IssuesTabs } from '@/components/issues/IssuesTabs'
import { OdooPushSection } from '@/components/erp/OdooPushSection'
import { EbomDataGrid } from '@/components/console/EbomDataGrid'
import { StructureMapModal } from '@/components/console/StructureMapModal'
import { convertEbomFile } from '@/lib/api'
import { deriveRunStatus, isPushBlockedByRules } from '@/lib/deriveRunStatus'
import { useIgnoredConflicts } from '@/hooks/useIgnoredConflicts'
import { useOdooPush } from '@/hooks/useOdooPush'
import { persistWorkspace, loadWorkspace } from '@/lib/sessionWorkspace'
import { bootstrapRowsFromConversion } from '@/lib/bootstrapRows'
import { BRAND } from '@/lib/brand'
import type { ConversionPayload, HierarchyNode } from '@/types/conversion'
import {
  ResolutionConsoleProvider,
  useResolutionConsole,
} from '@/contexts/ResolutionConsoleContext'
import { cloneRows, sourceItemsToRows, type EbomGridRow } from '@/types/ebomGrid'
import { diffRows, type RowDiff } from '@/lib/itemDiff'
import { CANONICAL_UNITS } from '@/lib/units'

interface LocationState {
  token?: string
  conversion?: ConversionPayload
  sourceItems?: EbomGridRow[]
  lineSheetFocus?: { issueCode: string; rowIds: string[] }
}

type Workspace = {
  token: string
  conversion: ConversionPayload
  sourceItems?: EbomGridRow[]
}

function readBootstrap(routerState: LocationState | null): Workspace | null {
  if (routerState?.token && routerState?.conversion) {
    return {
      token: routerState.token,
      conversion: routerState.conversion,
      sourceItems: routerState.sourceItems,
    }
  }
  const snap = loadWorkspace()
  if (!snap) return null
  return {
    token: snap.token,
    conversion: snap.conversion,
    sourceItems: snap.sourceItems,
  }
}

function DiffList(props: { diffs: RowDiff[] }) {
  if (!props.diffs.length) {
    return <p className="text-xs text-zinc-500">No differences vs original.</p>
  }
  return (
    <ul className="max-h-48 space-y-2 overflow-auto text-xs">
      {props.diffs.map((d, i) => {
        if (d.kind === 'added') {
          return (
            <li key={i} className="rounded border border-emerald-200/80 bg-emerald-50/50 px-2 py-1 dark:border-emerald-900/50 dark:bg-emerald-950/20">
              <span className="font-semibold text-emerald-800 dark:text-emerald-300">ADDED</span>{' '}
              <span className="font-mono">{d.row.item_code}</span>
            </li>
          )
        }
        if (d.kind === 'removed') {
          return (
            <li key={i} className="rounded border border-red-200/80 bg-red-50/50 px-2 py-1 dark:border-red-900/50 dark:bg-red-950/20">
              <span className="font-semibold text-red-800 dark:text-red-300">REMOVED</span>{' '}
              <span className="font-mono">{d.row.item_code}</span>
            </li>
          )
        }
        return (
          <li
            key={i}
            className="rounded border border-amber-200/80 bg-amber-50/40 px-2 py-1 dark:border-amber-900/50 dark:bg-amber-950/20"
          >
            <span className="font-semibold text-amber-900 dark:text-amber-300">MODIFIED</span>{' '}
            <span className="font-mono">{d.after.item_code}</span>
            <div className="mt-1 grid gap-1 font-mono text-[11px] text-zinc-700 dark:text-zinc-300">
              {d.fields.map((f) => {
                const b = d.before as unknown as Record<string, string | number>
                const a = d.after as unknown as Record<string, string | number>
                return (
                  <div key={f}>
                    <span className="text-zinc-500">{f}:</span>{' '}
                    <span className="line-through opacity-70">{String(b[f])}</span> →{' '}
                    <span className="font-medium">{String(a[f])}</span>
                  </div>
                )
              })}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function MbomWorkspace({ ws, setWs }: { ws: Workspace; setWs: (w: Workspace) => void }) {
  const navigate = useNavigate()
  const location = useLocation()
  const normUnitSelectRef = useRef<HTMLSelectElement>(null)
  const odoo = useOdooPush()
  const conflictActions = useIgnoredConflicts()
  const {
    conversion,
    rows,
    originalRows,
    previewError,
    previewBusy,
    impact,
    showDiff,
    setShowDiff,
    rowIssueMap,
    erpBlocked,
    erpBlockReasons,
    history,
    historyIndex,
    undo,
    redo,
    rollbackTo,
    requestMerge,
    requestSplit,
    requestBulkParent,
    requestNormalizeUnits,
    requestDelete,
    reparentByItemCode,
    setHighlightedItemCode,
    selectedIds,
    openLineSheetAtIssue,
    normUnitFocusTick,
    rehydrateServerStore,
  } = useResolutionConsole()

  const [selectedPathKey, setSelectedPathKey] = useState<string | null>(null)
  const [selectedNode, setSelectedNode] = useState<HierarchyNode | null>(null)
  const [selectedIsRoot, setSelectedIsRoot] = useState(false)
  const [bulkParentInput, setBulkParentInput] = useState('')
  const [normUnitPick, setNormUnitPick] = useState<string>('pcs')
  const [showSourceEditor, setShowSourceEditor] = useState(true)
  const [structureMapOpen, setStructureMapOpen] = useState(false)

  useEffect(() => {
    const st = location.state as LocationState | null
    const f = st?.lineSheetFocus
    if (f?.issueCode && f.rowIds?.length) {
      openLineSheetAtIssue(f.issueCode, f.rowIds)
      navigate(location.pathname, { replace: true, state: {} })
    }
  }, [location.state, location.pathname, navigate, openLineSheetAtIssue])

  useEffect(() => {
    if (normUnitFocusTick <= 0) return
    setShowSourceEditor(true)
    const id = window.requestAnimationFrame(() => {
      document.getElementById('normalize-units-bar')?.scrollIntoView({
        block: 'center',
        behavior: 'smooth',
      })
      normUnitSelectRef.current?.focus()
    })
    return () => window.cancelAnimationFrame(id)
  }, [normUnitFocusTick])

  const diffs = useMemo(() => diffRows(originalRows, rows), [originalRows, rows])

  const runStatus = useMemo(() => {
    if (erpBlocked) return 'BLOCKED' as const
    return deriveRunStatus(conversion)
  }, [erpBlocked, conversion])

  const pushBlocked =
    erpBlocked ||
    isPushBlockedByRules(conversion) ||
    odoo.phase === 'loading' ||
    odoo.phase === 'success'

  const handleReupload = useCallback(
    async (file: File) => {
      const r = await convertEbomFile(file)
      if (!r.ok || !r.token || !r.conversion) return
      const sourceItems = r.source_items?.length
        ? sourceItemsToRows(r.source_items as Record<string, unknown>[])
        : undefined
      const next: Workspace = {
        token: r.token,
        conversion: r.conversion,
        sourceItems,
      }
      setWs(next)
      persistWorkspace(r.token, r.conversion, sourceItems)
      setSelectedPathKey(null)
      setSelectedNode(null)
      odoo.reset()
    },
    [odoo, setWs],
  )

  const handlePush = useCallback(() => {
    void odoo.push(ws.token, { rehydrateServerStore })
  }, [ws.token, odoo, rehydrateServerStore])

  const onSelectNode = useCallback(
    (path: string[], node: HierarchyNode) => {
      setSelectedPathKey(path.join('›'))
      setSelectedNode(node)
      setSelectedIsRoot(path.length <= 1)
      setHighlightedItemCode(node.item_code.trim())
    },
    [setHighlightedItemCode],
  )

  const mbom = conversion.mbom
  const validParents = useMemo(() => {
    const s = new Set<string>()
    for (const r of rows) {
      const c = r.item_code.trim()
      if (c) s.add(c)
    }
    return [...s].sort()
  }, [rows])

  return (
    <AppShell>
      <TopBar
        productCode={mbom.product_code}
        productName={mbom.product_name}
        runStatus={runStatus}
        showWorkspaceActions
        onUploadSelectFile={(f) => void handleReupload(f)}
        onRunConversionClick={() => navigate('/')}
        pushDisabled={
          pushBlocked || odoo.phase === 'loading' || odoo.phase === 'success'
        }
        onPushClick={handlePush}
      />

      <main className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col gap-5 px-4 py-5 sm:px-6">
        <SummaryCards conversion={conversion} />

        <section className="rounded-lg border border-zinc-200 bg-white p-3 shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10 sm:p-4">
          <h2 className="font-display text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
            Resolution console
          </h2>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="rounded-md border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
              onClick={undo}
              disabled={historyIndex <= 0}
            >
              Undo
            </button>
            <button
              type="button"
              className="rounded-md border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
              onClick={redo}
              disabled={historyIndex >= history.length - 1}
            >
              Redo
            </button>
            <button
              type="button"
              className="rounded-md border border-amber-200/80 bg-amber-50/80 px-2.5 py-1.5 text-xs font-semibold text-amber-950 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100 dark:hover:bg-amber-950/70"
              onClick={() => {
                persistWorkspace(ws.token, conversion, rows)
                navigate('/resolve')
              }}
            >
              Conflict desk
            </button>
            <label className="flex items-center gap-1.5 text-xs text-zinc-600 dark:text-zinc-400">
              <span className="font-medium">Rollback</span>
              <select
                className="rounded border border-zinc-200 bg-white px-2 py-1 text-xs dark:border-zinc-600 dark:bg-zinc-950"
                value={historyIndex}
                onChange={(e) => rollbackTo(Number(e.target.value))}
              >
                {history.map((h, i) => (
                  <option key={h.id} value={i}>
                    {i + 1}. {h.label} · {new Date(h.ts).toLocaleTimeString()}
                  </option>
                ))}
              </select>
            </label>
            <label className="ml-2 flex cursor-pointer items-center gap-2 text-xs text-zinc-600 dark:text-zinc-400">
              <input
                type="checkbox"
                checked={showDiff}
                onChange={(e) => setShowDiff(e.target.checked)}
                className="rounded border-zinc-300"
              />
              Original vs current
            </label>
            {previewBusy ? (
              <span className="text-[11px] text-teal-700 dark:text-teal-400">Pipeline…</span>
            ) : null}
          </div>
          {previewError ? (
            <p
              className="mt-2 rounded-md border border-red-200 bg-red-50 px-2 py-1.5 text-xs text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
              role="alert"
            >
              {previewError}
            </p>
          ) : null}
          {impact?.lines?.length ? (
            <div className="mt-3 rounded-md border border-zinc-200 bg-zinc-50/80 px-3 py-2 dark:border-zinc-700 dark:bg-zinc-950/40">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
                Impact
              </p>
              <pre className="mt-1 whitespace-pre-wrap font-sans text-xs text-zinc-800 dark:text-zinc-200">
                {impact.lines.join('\n')}
              </pre>
            </div>
          ) : null}
          <div className="mt-2 text-[11px] text-zinc-500 dark:text-zinc-500">
            Change log: {history.length} snapshot(s) · current #{historyIndex + 1}
          </div>
        </section>

        {showDiff ? (
          <section className="rounded-lg border border-zinc-200 bg-white p-3 shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10 sm:p-4">
            <h2 className="font-display text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
              Diff (original → current)
            </h2>
            <DiffList diffs={diffs} />
          </section>
        ) : null}

        <section className="rounded-lg border border-zinc-200 bg-white p-3 shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10 sm:p-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-100 pb-3 dark:border-zinc-800">
            <div className="flex min-w-0 flex-wrap items-end gap-2">
              <h2 className="font-display text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
                Source grid
              </h2>
              {showSourceEditor ? (
                <span className="text-[11px] text-zinc-400">
                  {selectedIds.size} selected · edits apply locally; pipeline re-runs debounced
                </span>
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setShowSourceEditor((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  showSourceEditor
                    ? 'border-zinc-200 bg-zinc-50 text-zinc-800 hover:bg-zinc-100 dark:border-zinc-600 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-zinc-700'
                    : 'border-dashed border-zinc-300 text-zinc-500 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-400 dark:hover:bg-zinc-800'
                }`}
                aria-expanded={showSourceEditor}
                aria-controls="source-editor-panel"
              >
                {showSourceEditor ? (
                  <PanelBottomClose className="h-3.5 w-3.5" aria-hidden />
                ) : (
                  <PanelBottomOpen className="h-3.5 w-3.5" aria-hidden />
                )}
                {showSourceEditor ? 'Hide editor' : 'Show editor'}
              </button>
              <button
                type="button"
                onClick={() => setStructureMapOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-300 dark:hover:bg-zinc-800"
              >
                <Columns2 className="h-3.5 w-3.5" aria-hidden />
                EBOM / MBOM map
              </button>
            </div>
          </div>

          {showSourceEditor ? (
            <div id="source-editor-panel" className="mt-3">
              <div className="mb-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  className="rounded-md border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
                  onClick={requestMerge}
                  disabled={selectedIds.size < 2}
                >
                  Merge
                </button>
                <button
                  type="button"
                  className="rounded-md border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
                  onClick={requestSplit}
                  disabled={selectedIds.size < 1}
                >
                  Split
                </button>
                <button
                  type="button"
                  className="rounded-md border border-red-200 px-2.5 py-1.5 text-xs font-medium text-red-800 hover:bg-red-50 dark:border-red-900/50 dark:text-red-300 dark:hover:bg-red-950/30"
                  onClick={requestDelete}
                  disabled={selectedIds.size < 1}
                >
                  Delete
                </button>
                <div className="flex flex-wrap items-center gap-1">
                  <select
                    className="rounded border border-zinc-200 bg-white px-2 py-1 text-xs dark:border-zinc-600 dark:bg-zinc-950"
                    value={bulkParentInput}
                    onChange={(e) => setBulkParentInput(e.target.value)}
                  >
                    <option value="">Parent…</option>
                    {validParents.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="rounded-md border border-zinc-200 px-2 py-1 text-xs font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
                    disabled={!selectedIds.size}
                    onClick={() => requestBulkParent(bulkParentInput)}
                  >
                    Set parent
                  </button>
                </div>
                <div
                  className="flex flex-wrap items-center gap-1 rounded-md ring-offset-2 focus-within:ring-2 focus-within:ring-teal-500/60 dark:ring-offset-zinc-900"
                  id="normalize-units-bar"
                >
                  <select
                    ref={normUnitSelectRef}
                    aria-label="Normalize units target"
                    className="rounded border border-zinc-200 bg-white px-2 py-1 text-xs dark:border-zinc-600 dark:bg-zinc-950"
                    value={normUnitPick}
                    onChange={(e) => setNormUnitPick(e.target.value)}
                  >
                    {CANONICAL_UNITS.map((u) => (
                      <option key={u} value={u}>
                        {u}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="rounded-md border border-zinc-200 px-2 py-1 text-xs font-medium text-zinc-800 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-200 dark:hover:bg-zinc-800"
                    disabled={!selectedIds.size}
                    onClick={() => requestNormalizeUnits(normUnitPick)}
                  >
                    Normalize units
                  </button>
                </div>
              </div>
              <EbomDataGrid />
            </div>
          ) : null}

          {!showSourceEditor ? (
            <p className="mt-4 text-center text-sm text-zinc-500 dark:text-zinc-400">
              Editor is hidden — use “Show editor” above, or open “EBOM / MBOM map” for a read-only side-by-side
              structure.
            </p>
          ) : null}
        </section>

        <div className="grid min-h-[420px] flex-1 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(280px,380px)] lg:gap-6">
          <div className="flex min-h-0 flex-col gap-2">
            <h2 className="font-display text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
              MBOM hierarchy
            </h2>
            <p className="text-[10px] text-zinc-400 dark:text-zinc-500">
              Drag an item onto another to change parent (confirmed). Dots: valid / warning / broken. Use “EBOM /
              MBOM map” in Source grid for a read-only comparison.
            </p>
            <div className="min-h-0 flex-1">
              <MBOMTreeView
                key={ws.token}
                conversion={conversion}
                selectedPathKey={selectedPathKey}
                onSelectNode={onSelectNode}
                gridRows={rows}
                rowIssues={rowIssueMap}
                onReparentDrop={(child, parent) => reparentByItemCode(child, parent)}
              />
            </div>
          </div>
          <div className="flex min-h-0 flex-col gap-2">
            <h2 className="font-display text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
              Item details
            </h2>
            <div className="min-h-0 flex-1">
              <ItemDetailsPanel
                conversion={conversion}
                node={selectedNode}
                isRoot={selectedIsRoot}
              />
            </div>
          </div>
        </div>

        <IssuesTabs conversion={conversion} conflictActions={conflictActions} />

        <OdooPushSection
          conversion={conversion}
          token={ws.token}
          phase={odoo.phase}
          message={odoo.message}
          onPush={handlePush}
          erpGuardReasons={erpBlockReasons}
        />

        <p className="pb-2 text-center text-[11px] text-zinc-400 dark:text-zinc-600">
          {BRAND.name} · {BRAND.module}
        </p>
      </main>

      <StructureMapModal
        open={structureMapOpen}
        onClose={() => setStructureMapOpen(false)}
        rows={rows}
        conversion={conversion}
      />
    </AppShell>
  )
}

export function MbomPage() {
  const location = useLocation()
  const routerState = location.state as LocationState | null

  const [ws, setWs] = useState<Workspace | null>(() => readBootstrap(routerState))

  const bootRows = useMemo(() => {
    if (!ws) return []
    if (ws.sourceItems?.length) return cloneRows(ws.sourceItems)
    return bootstrapRowsFromConversion(ws.conversion)
  }, [ws])

  useEffect(() => {
    if (routerState?.token && routerState?.conversion) {
      persistWorkspace(
        routerState.token,
        routerState.conversion,
        routerState.sourceItems,
      )
    }
  }, [routerState?.token, routerState?.conversion, routerState?.sourceItems])

  if (!ws) {
    return <Navigate to="/" replace />
  }

  const originalSnapshot = useMemo(() => cloneRows(bootRows), [bootRows])

  return (
    <ResolutionConsoleProvider
      key={ws.token}
      token={ws.token}
      initialRows={bootRows}
      originalRows={originalSnapshot}
      initialConversion={ws.conversion}
    >
      <MbomWorkspace ws={ws} setWs={setWs} />
    </ResolutionConsoleProvider>
  )
}
