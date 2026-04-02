import { useMemo, type ReactNode } from 'react'
import { X } from 'lucide-react'
import type { ConversionPayload, HierarchyNode } from '@/types/conversion'
import type { EbomGridRow } from '@/types/ebomGrid'
import { buildDisplayTree } from '@/lib/mergeItemMetadata'
import { ebomChildrenOf, ebomRootRows } from '@/lib/buildEbomTreeFromRows'

type TreeAccent = 'teal' | 'violet'

const ACCENT = {
  teal: {
    ul: 'border-teal-400/55 dark:border-teal-600/45',
    elbow: 'bg-teal-400/90 dark:bg-teal-500/75',
    root: 'border-2 border-teal-600 bg-teal-100 shadow-sm dark:border-teal-500 dark:bg-teal-950/90',
    leaf: 'border-2 border-white bg-teal-500 shadow-sm ring-1 ring-teal-400/35 dark:border-zinc-950 dark:bg-teal-400 dark:ring-teal-500/25',
  },
  violet: {
    ul: 'border-violet-400/55 dark:border-violet-600/45',
    elbow: 'bg-violet-400/90 dark:bg-violet-500/75',
    root: 'border-2 border-violet-600 bg-violet-100 shadow-sm dark:border-violet-500 dark:bg-violet-950/90',
    leaf: 'border-2 border-white bg-violet-500 shadow-sm ring-1 ring-violet-400/35 dark:border-zinc-950 dark:bg-violet-400 dark:ring-violet-500/25',
  },
} as const

function TreeRowFrame(props: {
  accent: TreeAccent
  isRootRow: boolean
  children: ReactNode
}) {
  const a = ACCENT[props.accent]
  return (
    <div className="relative flex gap-0">
      <div
        className={`flex w-7 shrink-0 flex-col items-center ${props.isRootRow ? 'pt-1' : 'pt-2'}`}
        aria-hidden
      >
        {props.isRootRow ? (
          <span className={`h-3 w-3 shrink-0 rounded-sm ${a.root}`} />
        ) : (
          <span className={`relative z-[1] h-2.5 w-2.5 shrink-0 rounded-full ${a.leaf}`} />
        )}
      </div>
      <div className="min-w-0 flex-1 border-b border-zinc-100 py-2 pr-2 dark:border-zinc-800/90">
        {props.children}
      </div>
    </div>
  )
}

/** Horizontal segment from the nested list’s vertical spine to the node marker */
function TreeElbow(props: { accent: TreeAccent }) {
  const c = ACCENT[props.accent].elbow
  return (
    <span
      className={`pointer-events-none absolute -left-3.5 top-[17px] z-0 h-0.5 w-3.5 ${c}`}
      aria-hidden
    />
  )
}

function EbomViewBranch({
  rows,
  productCode,
  parentItemCode,
  depth,
}: {
  rows: EbomGridRow[]
  productCode: string
  parentItemCode: string | null
  depth: number
}) {
  const list =
    parentItemCode === null
      ? ebomRootRows(rows, productCode)
      : ebomChildrenOf(rows, parentItemCode)

  if (!list.length && parentItemCode === null) {
    return (
      <p className="px-3 py-2 text-xs text-zinc-500 dark:text-zinc-400">
        No source lines, or no root-level parents (empty / FINAL / product).
      </p>
    )
  }

  const nestedUl =
    depth > 0
      ? `mt-0.5 list-none space-y-0 border-l-2 pl-3.5 ml-2 ${ACCENT.teal.ul}`
      : 'list-none space-y-0'

  return (
    <ul className={nestedUl}>
      {list.map((r) => (
        <li key={r.rowId} className="relative">
          {depth > 0 ? <TreeElbow accent="teal" /> : null}
          <TreeRowFrame accent="teal" isRootRow={depth === 0}>
            <div className="font-mono text-[11px] leading-snug text-zinc-800 dark:text-zinc-200">
              <span className="font-semibold text-teal-800 dark:text-teal-300">{r.item_code.trim() || '—'}</span>
              <span className="mx-1.5 text-zinc-400">·</span>
              <span className="text-zinc-600 dark:text-zinc-400">{r.qty}</span>
              <span className="text-zinc-500">{r.unit ? ` ${r.unit}` : ''}</span>
              {r.description ? (
                <span className="mt-1 block border-l-2 border-teal-200/60 pl-2 text-[10px] font-sans font-normal leading-relaxed text-zinc-600 dark:border-teal-800/50 dark:text-zinc-500">
                  {r.description}
                </span>
              ) : null}
            </div>
          </TreeRowFrame>
          <EbomViewBranch
            rows={rows}
            productCode={productCode}
            parentItemCode={r.item_code.trim()}
            depth={depth + 1}
          />
        </li>
      ))}
    </ul>
  )
}

function MbomViewNode({ node, depth }: { node: HierarchyNode; depth: number }) {
  const children = node.children ?? []
  const isRoot = depth === 0
  const childUlClass =
    children.length > 0
      ? `mt-0.5 list-none space-y-0 border-l-2 pl-3.5 ml-2 ${ACCENT.violet.ul}`
      : ''

  return (
    <li className="relative">
      {depth > 0 ? <TreeElbow accent="violet" /> : null}
      <TreeRowFrame accent="violet" isRootRow={isRoot}>
        <div className="font-mono text-[11px] leading-snug text-zinc-800 dark:text-zinc-200">
          <span className="font-semibold text-violet-800 dark:text-violet-300">{node.item_code}</span>
          {!isRoot ? (
            <>
              <span className="mx-1.5 text-zinc-400">·</span>
              <span className="text-zinc-600 dark:text-zinc-400">{node.qty ?? '—'}</span>
              <span className="text-zinc-500">{node.unit ? ` ${node.unit}` : ''}</span>
            </>
          ) : null}
          {node.description ? (
            <span className="mt-1 block border-l-2 border-violet-200/60 pl-2 text-[10px] font-sans font-normal leading-relaxed text-zinc-600 dark:border-violet-800/50 dark:text-zinc-500">
              {node.description}
            </span>
          ) : null}
          {node.assembly_code && !isRoot ? (
            <span className="ml-2 inline-block rounded bg-zinc-200 px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wide text-zinc-600 dark:bg-zinc-700 dark:text-zinc-400">
              {node.assembly_code}
            </span>
          ) : null}
        </div>
      </TreeRowFrame>
      {children.length > 0 ? (
        <ul className={childUlClass}>
          {children.map((ch, i) => (
            <MbomViewNode key={`${ch.item_code}-${i}-${depth}`} node={ch} depth={depth + 1} />
          ))}
        </ul>
      ) : null}
    </li>
  )
}

export function StructureMapModal(props: {
  open: boolean
  onClose: () => void
  rows: EbomGridRow[]
  conversion: ConversionPayload
}) {
  const productCode = props.conversion.mbom.product_code
  const productName = props.conversion.mbom.product_name

  const mbomRoot = useMemo(
    () => buildDisplayTree(props.conversion.mbom),
    [props.conversion.mbom],
  )

  if (!props.open) return null

  return (
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center bg-black/60 p-3 backdrop-blur-sm sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="structure-map-title"
    >
      <div className="flex max-h-[92vh] w-full max-w-[1400px] flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-950">
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800 sm:px-5">
          <div>
            <h2
              id="structure-map-title"
              className="font-display text-sm font-semibold text-zinc-900 dark:text-zinc-50"
            >
              Structure map · view only
            </h2>
            <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
              Branches show parent/child links. Left = grid source; right = converted MBOM (same shape as the
              interactive tree).
            </p>
            <p className="mt-1 font-mono text-[11px] text-zinc-600 dark:text-zinc-300">
              {productCode} — {productName}
            </p>
          </div>
          <button
            type="button"
            onClick={props.onClose}
            className="rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
            aria-label="Close"
          >
            <X className="h-5 w-5" />
          </button>
        </header>

        <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-zinc-200 bg-zinc-50/40 dark:divide-zinc-800 dark:bg-zinc-950/50 lg:grid-cols-2 lg:divide-x lg:divide-y-0">
          <div className="flex min-h-0 min-h-[40vh] flex-col lg:min-h-[70vh]">
            <div className="shrink-0 border-b border-zinc-200 bg-teal-50/90 px-3 py-2 dark:border-zinc-800 dark:bg-teal-950/35">
              <p className="text-[10px] font-bold uppercase tracking-wider text-teal-900 dark:text-teal-200">
                Source (EBOM)
              </p>
              <p className="text-[10px] text-teal-800/85 dark:text-teal-300/85">
                Vertical spine + elbow = one level deeper; square = product / top level
              </p>
            </div>
            <div className="min-h-0 flex-1 overflow-auto bg-white px-2 py-2 dark:bg-zinc-950 sm:px-3">
              <EbomViewBranch rows={props.rows} productCode={productCode} parentItemCode={null} depth={0} />
            </div>
          </div>

          <div className="flex min-h-0 min-h-[40vh] flex-col lg:min-h-[70vh]">
            <div className="shrink-0 border-b border-zinc-200 bg-violet-50/90 px-3 py-2 dark:border-zinc-800 dark:bg-violet-950/30">
              <p className="text-[10px] font-bold uppercase tracking-wider text-violet-900 dark:text-violet-200">
                Manufacturing (MBOM)
              </p>
              <p className="text-[10px] text-violet-800/85 dark:text-violet-300/85">
                Same hierarchy as the MBOM tree panel · read-only
              </p>
            </div>
            <div className="min-h-0 flex-1 overflow-auto bg-white px-2 py-2 dark:bg-zinc-950 sm:px-3">
              <ul className="list-none space-y-0">
                <MbomViewNode node={mbomRoot} depth={0} />
              </ul>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
