import { useEffect, useMemo, useRef } from 'react'
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from '@tanstack/react-table'
import { useResolutionConsole } from '@/contexts/ResolutionConsoleContext'
import type { EbomGridRow } from '@/types/ebomGrid'
import { CANONICAL_UNITS } from '@/lib/units'
import { SPEC_PRESETS } from '@/lib/categories'
import type { GridFocusColumnId } from '@/lib/issueCodeFocus'

const columnHelper = createColumnHelper<EbomGridRow>()

function rowTone(
  issues: { severity: string }[] | undefined,
): 'err' | 'warn' | '' {
  if (!issues?.length) return ''
  if (issues.some((i) => i.severity === 'ERROR')) return 'err'
  if (issues.some((i) => i.severity === 'WARNING')) return 'warn'
  return ''
}

function cellFocusCls(
  lineSheetFocus: { rowIds: string[]; columns: GridFocusColumnId[] } | null,
  rowId: string,
  col: GridFocusColumnId,
): string {
  if (!lineSheetFocus?.rowIds.includes(rowId)) return ''
  if (!lineSheetFocus.columns.includes(col)) return ''
  return 'ring-2 ring-amber-500 ring-offset-1 dark:ring-amber-400 dark:ring-offset-zinc-950'
}

export function EbomDataGrid() {
  const {
    rows,
    updateRow,
    rowIssueMap,
    selectedIds,
    toggleSelect,
    selectAll,
    clearSelection,
    highlightedItemCode,
    lineSheetFocus,
    clearLineSheetFocus,
    focusLineSheetOnIssue,
  } = useResolutionConsole()

  useEffect(() => {
    if (!lineSheetFocus) return
    const t = window.setTimeout(() => clearLineSheetFocus(), 12000)
    return () => window.clearTimeout(t)
  }, [lineSheetFocus, clearLineSheetFocus])

  const parentOptions = useMemo(() => {
    const c = new Set<string>()
    for (const r of rows) {
      const x = r.item_code.trim()
      if (x) c.add(x)
    }
    return [...c].sort()
  }, [rows])

  const columns = useMemo(
    () => [
      columnHelper.display({
        id: 'select',
        header: () => (
          <input
            type="checkbox"
            aria-label="Select all rows"
            checked={rows.length > 0 && rows.every((r) => selectedIds.has(r.rowId))}
            onChange={(e) => {
              if (e.target.checked) selectAll()
              else clearSelection()
            }}
            className="rounded border-zinc-300"
          />
        ),
        cell: (info) => (
          <input
            type="checkbox"
            aria-label={`Select ${info.row.original.item_code}`}
            checked={selectedIds.has(info.row.original.rowId)}
            onChange={() => toggleSelect(info.row.original.rowId)}
            className="rounded border-zinc-300"
          />
        ),
        size: 36,
      }),
      columnHelper.accessor('item_code', {
        header: 'item_code',
        cell: (info) => {
          const rid = info.row.original.rowId
          return (
            <input
              data-grid-row={rid}
              data-grid-col="item_code"
              className={`w-full min-w-[100px] rounded border border-zinc-200 bg-white px-1.5 py-1 font-mono text-xs text-zinc-900 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-100 ${cellFocusCls(lineSheetFocus, rid, 'item_code')}`}
              title="Restricted: changing code can break parent links; fix parents after rename."
              value={info.getValue()}
              onChange={(e) => updateRow(rid, { item_code: e.target.value })}
            />
          )
        },
      }),
      columnHelper.accessor('description', {
        header: 'description',
        cell: (info) => {
          const rid = info.row.original.rowId
          return (
            <input
              data-grid-row={rid}
              data-grid-col="description"
              className={`w-full min-w-[160px] rounded border border-zinc-200 bg-white px-1.5 py-1 text-xs text-zinc-900 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-100 ${cellFocusCls(lineSheetFocus, rid, 'description')}`}
              value={info.getValue()}
              onChange={(e) => updateRow(rid, { description: e.target.value })}
            />
          )
        },
      }),
      columnHelper.accessor('qty', {
        header: 'qty',
        cell: (info) => {
          const rid = info.row.original.rowId
          return (
            <input
              type="number"
              step="any"
              data-grid-row={rid}
              data-grid-col="qty"
              className={`w-full min-w-[72px] rounded border border-zinc-200 bg-white px-1.5 py-1 text-xs tabular-nums text-zinc-900 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-100 ${cellFocusCls(lineSheetFocus, rid, 'qty')}`}
              value={Number.isNaN(info.getValue()) ? '' : info.getValue()}
              onChange={(e) => {
                const v = parseFloat(e.target.value)
                updateRow(rid, {
                  qty: e.target.value === '' || Number.isNaN(v) ? NaN : v,
                })
              }}
            />
          )
        },
      }),
      columnHelper.accessor('unit', {
        header: 'unit',
        cell: (info) => {
          const rid = info.row.original.rowId
          return (
            <select
              data-grid-row={rid}
              data-grid-col="unit"
              className={`w-full min-w-[64px] rounded border border-zinc-200 bg-white px-1 py-1 text-xs text-zinc-900 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-100 ${cellFocusCls(lineSheetFocus, rid, 'unit')}`}
              value={info.getValue()}
              onChange={(e) => updateRow(rid, { unit: e.target.value })}
            >
              {!CANONICAL_UNITS.includes(info.getValue() as (typeof CANONICAL_UNITS)[number]) ? (
                <option value={info.getValue()}>{info.getValue()} (custom)</option>
              ) : null}
              {CANONICAL_UNITS.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
          )
        },
      }),
      columnHelper.accessor('parent', {
        header: 'parent',
        cell: (info) => {
          const rid = info.row.original.rowId
          return (
            <select
              data-grid-row={rid}
              data-grid-col="parent"
              className={`w-full min-w-[100px] rounded border border-zinc-200 bg-white px-1 py-1 font-mono text-xs text-zinc-900 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-100 ${cellFocusCls(lineSheetFocus, rid, 'parent')}`}
              value={info.getValue().trim()}
              onChange={(e) => updateRow(rid, { parent: e.target.value })}
            >
              <option value="">(root)</option>
              {parentOptions.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          )
        },
      }),
      columnHelper.accessor('category', {
        header: 'type / spec',
        cell: (info) => {
          const v = info.getValue()
          const rid = info.row.original.rowId
          const inPreset = SPEC_PRESETS.includes(v as (typeof SPEC_PRESETS)[number])
          const selectVal = inPreset ? v : ''
          const catRing = cellFocusCls(lineSheetFocus, rid, 'category')
          return (
            <div className="flex min-w-[160px] flex-col gap-1 sm:flex-row sm:items-center">
              <select
                data-grid-row={rid}
                data-grid-col="category"
                className={`w-full rounded border border-zinc-200 bg-white px-1 py-1 text-xs text-zinc-900 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-100 ${catRing}`}
                value={selectVal}
                onChange={(e) => updateRow(rid, { category: e.target.value })}
              >
                <option value="">— custom —</option>
                {SPEC_PRESETS.filter(Boolean).map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
              <input
                data-grid-row={rid}
                data-grid-col="category"
                className={`w-full rounded border border-dashed border-zinc-300 bg-white px-1 py-1 font-mono text-[11px] text-zinc-800 dark:border-zinc-600 dark:bg-zinc-950 dark:text-zinc-200 ${catRing}`}
                placeholder="free text / override"
                value={v}
                onChange={(e) => updateRow(rid, { category: e.target.value })}
              />
            </div>
          )
        },
      }),
      columnHelper.display({
        id: 'issues',
        header: 'validation',
        cell: (info) => {
          const list = rowIssueMap.get(info.row.original.rowId) ?? []
          if (!list.length) return <span className="text-[11px] text-zinc-400">—</span>
          return (
            <ul className="max-w-[240px] space-y-1 text-[11px] leading-snug">
              {list.map((i, idx) => (
                <li key={`${i.code}-${idx}`}>
                  <button
                    type="button"
                    className={`w-full rounded-md border px-1.5 py-1 text-left transition-colors hover:bg-amber-50 dark:hover:bg-amber-950/40 ${
                      i.severity === 'ERROR'
                        ? 'border-red-200/80 bg-red-50/50 text-red-800 dark:border-red-900/50 dark:bg-red-950/20 dark:text-red-300'
                        : 'border-amber-200/80 bg-amber-50/40 text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/25 dark:text-amber-200'
                    }`}
                    title={`${i.message} — click to jump to the right cells`}
                    onClick={() => focusLineSheetOnIssue(info.row.original.rowId, i.code)}
                  >
                    <span className="font-mono font-semibold">{i.code}</span>
                    <span className="mt-0.5 block font-sans text-[10px] font-normal opacity-90">
                      {i.message}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )
        },
      }),
    ],
    [
      rows,
      parentOptions,
      rowIssueMap,
      selectedIds,
      toggleSelect,
      selectAll,
      clearSelection,
      updateRow,
      lineSheetFocus,
      focusLineSheetOnIssue,
    ],
  )

  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  })

  const firstHighlightRef = useRef<HTMLTableRowElement | null>(null)
  const focusRowId = lineSheetFocus?.rowIds[0]
  const highlightRowIndex = useMemo(() => {
    if (focusRowId) {
      const i = rows.findIndex((r) => r.rowId === focusRowId)
      if (i >= 0) return i
    }
    if (!highlightedItemCode) return -1
    const t = highlightedItemCode.trim()
    return rows.findIndex((r) => r.item_code.trim() === t)
  }, [focusRowId, highlightedItemCode, rows])

  useEffect(() => {
    if (highlightRowIndex < 0) return
    firstHighlightRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [highlightRowIndex, rows])

  useEffect(() => {
    if (!lineSheetFocus) return
    const id = lineSheetFocus.rowIds[0]
    if (!id) return
    const prefer = lineSheetFocus.columns.includes('unit')
      ? 'unit'
      : lineSheetFocus.columns.includes('qty')
        ? 'qty'
        : null
    if (!prefer) return
    const t = window.setTimeout(() => {
      const el = document.querySelector(
        `[data-grid-row="${id}"][data-grid-col="${prefer}"]`,
      ) as HTMLElement | null
      el?.focus()
    }, 350)
    return () => window.clearTimeout(t)
  }, [lineSheetFocus])

  return (
    <div className="overflow-auto rounded-lg border border-zinc-200 bg-white shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10">
      <table className="w-full min-w-[900px] border-collapse text-left text-xs">
        <thead>
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id} className="border-b border-zinc-200 bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-900/80">
              {hg.headers.map((h) => (
                <th
                  key={h.id}
                  className="sticky top-0 z-[1] px-2 py-2 font-display text-[10px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400"
                  style={{ width: h.getSize() }}
                >
                  {h.isPlaceholder ? null : flexRender(h.column.columnDef.header, h.getContext())}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => {
            const issues = rowIssueMap.get(row.original.rowId)
            const tone = rowTone(issues)
            const hi = highlightRowIndex >= 0 && row.index === highlightRowIndex
            return (
              <tr
                key={row.id}
                ref={(el) => {
                  if (hi && el) firstHighlightRef.current = el
                }}
                className={`border-b border-zinc-100 dark:border-zinc-800 ${
                  tone === 'err'
                    ? 'bg-red-50/90 dark:bg-red-950/25'
                    : tone === 'warn'
                      ? 'bg-amber-50/80 dark:bg-amber-950/20'
                      : ''
                } ${hi ? 'ring-1 ring-inset ring-teal-400/80 dark:ring-teal-600' : ''}`}
              >
                {row.getVisibleCells().map((cell) => (
                  <td key={cell.id} className="align-top px-2 py-1.5">
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
