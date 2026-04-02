import type {
  ClassificationDetail,
  ConversionPayload,
  DecisionTraceRow,
  HierarchyNode,
  MBOMDict,
} from '@/types/conversion'

export function buildMetadataMaps(conversion: ConversionPayload) {
  const detailsByCode = new Map<string, ClassificationDetail>()
  for (const d of conversion.classification_details ?? []) {
    detailsByCode.set(d.item_code.trim(), d)
  }
  const traceByCode = new Map<string, DecisionTraceRow>()
  for (const t of conversion.decision_traces ?? []) {
    traceByCode.set(t.item_code.trim(), t)
  }
  return { detailsByCode, traceByCode }
}

export interface MergedNodeRow {
  node: HierarchyNode
  detail?: ClassificationDetail
  trace?: DecisionTraceRow
}

export function mergeNodeMeta(
  node: HierarchyNode,
  detailsByCode: Map<string, ClassificationDetail>,
  traceByCode: Map<string, DecisionTraceRow>,
): MergedNodeRow {
  const code = node.item_code?.trim() ?? ''
  return {
    node,
    detail: detailsByCode.get(code),
    trace: traceByCode.get(code),
  }
}

/** Virtual root wrapping `mbom.hierarchy` or a synthetic tree from flat assemblies. */
export function buildDisplayTree(mbom: MBOMDict): HierarchyNode {
  const children =
    mbom.hierarchy && mbom.hierarchy.length > 0
      ? mbom.hierarchy
      : assembliesToHierarchy(mbom)

  return {
    item_code: mbom.product_code,
    description: mbom.product_name,
    qty: 1,
    unit: 'ea',
    assembly_code: '',
    assembly_name: 'Final product',
    children,
  }
}

function assembliesToHierarchy(mbom: MBOMDict): HierarchyNode[] {
  return mbom.assemblies.map((asm) => ({
    item_code: asm.code,
    description: asm.name,
    qty: 1,
    unit: 'ea',
    assembly_code: asm.code,
    assembly_name: asm.name,
    children: asm.components.map((c) => ({
      ...c,
      assembly_code: asm.code,
      assembly_name: asm.name,
    })),
  }))
}

export function formatDecisionTraceTooltip(trace: DecisionTraceRow | undefined): string {
  if (!trace) return ''
  const d = trace.decision_trace
  const lines = [
    `Classification: ${d.classification}`,
    `Confidence: ${d.confidence ?? '—'}`,
    `Normalized: ${d.normalized ? 'yes' : 'no'}`,
    `Merge type: ${d.merge_type ?? '—'}`,
    `Parent: ${d.final_parent ?? '—'}`,
    `Transformations: ${(d.transformation ?? []).join(', ') || '—'}`,
  ]
  return lines.join('\n')
}

export function warningsForItem(
  itemCode: string,
  generationWarnings: string[] | undefined,
): string[] {
  const code = itemCode.trim()
  return (generationWarnings ?? []).filter((w) => w.includes(code))
}
