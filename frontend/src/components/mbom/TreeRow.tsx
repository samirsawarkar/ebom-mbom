import { memo } from 'react'
import { AlertTriangle, ChevronDown, ChevronRight, Layers, Wrench } from 'lucide-react'
import type { MergedNodeRow } from '@/lib/mergeItemMetadata'
import { TreeIndent } from '@/components/mbom/TreeIndent'

const MIME = 'application/x-vinyas-bom-item'

export const TreeRow = memo(function TreeRow(props: {
  row: MergedNodeRow
  depth: number
  hasChildren: boolean
  expanded: boolean
  onToggle: () => void
  selected: boolean
  onSelect: () => void
  tooltip: string
  hasConflict: boolean
  isRoot: boolean
  itemCode: string
  nodeHealth?: 'error' | 'warn' | 'ok'
  onReparentDrop?: (childCode: string, newParentCode: string) => void
}) {
  const { node, detail } = props.row
  const phantom = detail?.is_phantom
  const consumable = detail?.is_consumable

  const health = props.nodeHealth ?? 'ok'
  const healthTitle =
    health === 'error' ? 'Broken (blocking)' : health === 'warn' ? 'Unresolved / warning' : 'Valid'

  return (
    <div
      role="row"
      tabIndex={0}
      title={props.tooltip}
      draggable={Boolean(props.onReparentDrop)}
      onDragStart={(e) => {
        if (!props.onReparentDrop) return
        e.dataTransfer.setData(MIME, props.itemCode)
        e.dataTransfer.effectAllowed = 'move'
      }}
      onDragOver={(e) => {
        if (!props.onReparentDrop) return
        e.preventDefault()
        e.dataTransfer.dropEffect = 'move'
      }}
      onDrop={(e) => {
        if (!props.onReparentDrop) return
        e.preventDefault()
        const child = e.dataTransfer.getData(MIME)
        if (!child || child === props.itemCode) return
        props.onReparentDrop(child, props.itemCode)
      }}
      onClick={props.onSelect}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          props.onSelect()
        }
      }}
      className={`flex cursor-pointer items-center gap-1 border-b border-zinc-100 py-2 pr-2 text-left text-sm transition-colors hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/60 ${
        props.selected
          ? 'bg-teal-50/90 ring-1 ring-inset ring-teal-200/90 dark:bg-teal-950/35 dark:ring-teal-800'
          : ''
      }`}
    >
      <TreeIndent depth={props.depth} />
      <div className="flex w-6 shrink-0 items-center justify-center">
        {props.hasChildren ? (
          <button
            type="button"
            aria-expanded={props.expanded}
            className="rounded p-0.5 text-zinc-500 hover:bg-zinc-200/80 hover:text-zinc-800 dark:text-zinc-400 dark:hover:bg-zinc-700 dark:hover:text-zinc-100"
            onClick={(e) => {
              e.stopPropagation()
              props.onToggle()
            }}
          >
            {props.expanded ? (
              <ChevronDown className="h-4 w-4" aria-hidden />
            ) : (
              <ChevronRight className="h-4 w-4" aria-hidden />
            )}
          </button>
        ) : (
          <span className="inline-block w-4" />
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className="inline-block h-2 w-2 shrink-0 rounded-full"
            style={{
              backgroundColor:
                health === 'error'
                  ? '#ef4444'
                  : health === 'warn'
                    ? '#eab308'
                    : '#22c55e',
            }}
            title={healthTitle}
            aria-label={healthTitle}
          />
          <span className="font-mono text-xs font-semibold text-zinc-900 dark:text-zinc-100">
            {node.item_code}
          </span>
          {node.assembly_code && !props.isRoot ? (
            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
              ASM
            </span>
          ) : props.isRoot ? (
            <span className="rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-teal-900 dark:bg-teal-950/50 dark:text-teal-300">
              L0
            </span>
          ) : null}
          {props.hasConflict ? (
            <AlertTriangle
              className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-500"
              aria-label="Conflict"
            />
          ) : null}
          {consumable ? (
            <Wrench
              className="h-3.5 w-3.5 shrink-0 text-zinc-500 dark:text-zinc-400"
              aria-label="Consumable"
            />
          ) : null}
          {phantom ? (
            <Layers
              className="h-3.5 w-3.5 shrink-0 text-zinc-500 dark:text-zinc-400"
              aria-label="Phantom"
            />
          ) : null}
        </div>
        <p className="truncate text-xs text-zinc-600 dark:text-zinc-400">
          {node.description}
        </p>
      </div>
      <div className="shrink-0 text-right text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
        {props.isRoot ? null : (
          <>
            {node.qty ?? '—'} {node.unit ?? ''}
          </>
        )}
      </div>
    </div>
  )
})

TreeRow.displayName = 'TreeRow'
