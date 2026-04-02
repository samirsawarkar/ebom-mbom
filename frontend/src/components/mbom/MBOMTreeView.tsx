import { useCallback, useMemo, useState } from 'react'
import type { ConversionPayload, HierarchyNode } from '@/types/conversion'
import type { EbomGridRow } from '@/types/ebomGrid'
import {
  buildDisplayTree,
  buildMetadataMaps,
  formatDecisionTraceTooltip,
  mergeNodeMeta,
} from '@/lib/mergeItemMetadata'
import { healthByItemCode, type NodeHealth } from '@/lib/rowValidation'
import type { RowIssue } from '@/types/ebomGrid'
import { TreeRow } from '@/components/mbom/TreeRow'

function pathKey(path: string[]) {
  return path.join('›')
}

function TreeSubtree(props: {
  node: HierarchyNode
  path: string[]
  depth: number
  isRoot: boolean
  expanded: Set<string>
  toggle: (code: string) => void
  selectedKey: string | null
  onSelectNode: (path: string[], node: HierarchyNode) => void
  detailsByCode: ReturnType<typeof buildMetadataMaps>['detailsByCode']
  traceByCode: ReturnType<typeof buildMetadataMaps>['traceByCode']
  conflictCodes: Set<string>
  healthByCode: Map<string, NodeHealth>
  onReparentDrop?: (childCode: string, newParentCode: string) => void
}) {
  const code = props.node.item_code
  const children = props.node.children ?? []
  const hasChildren = children.length > 0
  const expanded = props.expanded.has(code)
  const row = mergeNodeMeta(props.node, props.detailsByCode, props.traceByCode)
  const key = pathKey(props.path)
  const tooltip = formatDecisionTraceTooltip(row.trace)
  const hasConflict = props.conflictCodes.has(code.trim())
  const nodeHealth = props.healthByCode.get(code.trim()) ?? 'ok'

  return (
    <>
      <TreeRow
        row={row}
        depth={props.depth}
        hasChildren={hasChildren}
        expanded={expanded}
        onToggle={() => props.toggle(code)}
        selected={props.selectedKey === key}
        onSelect={() => props.onSelectNode(props.path, props.node)}
        tooltip={tooltip}
        hasConflict={hasConflict}
        isRoot={props.isRoot}
        itemCode={code}
        nodeHealth={nodeHealth}
        onReparentDrop={props.onReparentDrop}
      />
      {hasChildren && expanded
        ? children.map((ch, idx) => (
            <TreeSubtree
              key={`${key}-${idx}-${ch.item_code}`}
              node={ch}
              path={[...props.path, ch.item_code]}
              depth={props.depth + 1}
              isRoot={false}
              expanded={props.expanded}
              toggle={props.toggle}
              selectedKey={props.selectedKey}
              onSelectNode={props.onSelectNode}
              detailsByCode={props.detailsByCode}
              traceByCode={props.traceByCode}
              conflictCodes={props.conflictCodes}
              healthByCode={props.healthByCode}
              onReparentDrop={props.onReparentDrop}
            />
          ))
        : null}
    </>
  )
}

export function MBOMTreeView(props: {
  conversion: ConversionPayload
  selectedPathKey: string | null
  onSelectNode: (path: string[], node: HierarchyNode) => void
  gridRows?: EbomGridRow[]
  rowIssues?: Map<string, RowIssue[]>
  onReparentDrop?: (childCode: string, newParentCode: string) => void
}) {
  const displayRoot = useMemo(
    () => buildDisplayTree(props.conversion.mbom),
    [props.conversion.mbom],
  )
  const { detailsByCode, traceByCode } = useMemo(
    () => buildMetadataMaps(props.conversion),
    [props.conversion],
  )
  const conflictCodes = useMemo(() => {
    const s = new Set<string>()
    for (const c of props.conversion.normalization_report?.conflicts ?? []) {
      s.add((c.item_code ?? '').trim())
    }
    return s
  }, [props.conversion.normalization_report?.conflicts])

  const healthByCode = useMemo(() => {
    if (props.gridRows?.length && props.rowIssues) {
      return healthByItemCode(props.gridRows, props.rowIssues)
    }
    const m = new Map<string, NodeHealth>()
    for (const code of conflictCodes) {
      if (code) m.set(code, 'warn')
    }
    return m
  }, [props.gridRows, props.rowIssues, conflictCodes])

  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const s = new Set<string>()
    s.add(displayRoot.item_code)
    return s
  })

  const toggle = useCallback((itemCode: string) => {
    setExpanded((prev) => {
      const n = new Set(prev)
      if (n.has(itemCode)) n.delete(itemCode)
      else n.add(itemCode)
      return n
    })
  }, [])

  return (
    <div
      className="overflow-auto rounded-lg border border-zinc-200 bg-white shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10"
      role="tree"
    >
      <div className="min-w-[320px] px-2 py-1">
        <TreeSubtree
          node={displayRoot}
          path={[displayRoot.item_code]}
          depth={0}
          isRoot
          expanded={expanded}
          toggle={toggle}
          selectedKey={props.selectedPathKey}
          onSelectNode={props.onSelectNode}
          detailsByCode={detailsByCode}
          traceByCode={traceByCode}
          conflictCodes={conflictCodes}
          healthByCode={healthByCode}
          onReparentDrop={props.onReparentDrop}
        />
      </div>
    </div>
  )
}
