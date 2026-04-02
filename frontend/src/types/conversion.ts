/** Mirrors `ConversionResult.to_dict()` + `MBOMTree.to_dict()` shapes. */

export interface MBOMSummary {
  total_assemblies: number
  total_components: number
  unclassified_count: number
}

export interface EBOMItemDict {
  item_code: string
  description: string
  qty: number
  unit: string
  category?: string
  parent?: string | null
  merge_source_items?: Record<string, unknown>[]
  resolution_confidence?: number
  merge_type?: string
}

export interface AssemblyDict {
  code: string
  name: string
  level: number
  components: EBOMItemDict[]
}

export interface HierarchyNode extends EBOMItemDict {
  assembly_code?: string
  assembly_name?: string
  children?: HierarchyNode[]
}

export interface MBOMDict {
  product_code: string
  product_name: string
  level: number
  assemblies: AssemblyDict[]
  unclassified: EBOMItemDict[]
  summary: MBOMSummary
  hierarchy?: HierarchyNode[]
}

export interface ClassificationDetail {
  item_code: string
  assembly: string
  confidence: number | null
  reason: string
  is_phantom?: boolean
  is_consumable?: boolean
  transformation_applied?: string[]
}

export interface NormalizationConflict {
  item_code: string
  issue: string
  reason: string
  reason_label?: string
  severity: 'HIGH' | 'MEDIUM' | 'LOW' | string
  candidates?: Record<string, unknown>[]
}

export interface NormalizationReport {
  merged_items?: unknown[]
  conflicts?: NormalizationConflict[]
}

export interface RejectedItem {
  item_code: string
  description: string
  reason: string
}

export interface DecisionTraceInner {
  normalized: boolean
  merged_from: unknown[]
  classification: string
  confidence: number | null
  transformation: string[]
  final_parent: string | null | undefined
  merge_type: string | null | undefined
}

export interface DecisionTraceRow {
  item_code: string
  final_qty: number
  decision_trace: DecisionTraceInner
}

export interface ConversionPayload {
  mbom: MBOMDict
  classification_report: Record<string, unknown> & {
    accuracy_pct?: number
    classification_low_quarantine?: { item_code?: string; reason?: string }[]
  }
  classification_details: ClassificationDetail[]
  normalization_report: NormalizationReport
  resolution_report?: Record<string, unknown>
  rejected_items: RejectedItem[]
  status: string
  decision_traces?: DecisionTraceRow[]
  generation_warnings?: string[]
  production_safety_report?: {
    block_erp?: boolean
    quarantined?: { item_code?: string; reason?: string; severity?: string }[]
  }
}

export interface WebConvertResponse {
  ok: boolean
  token?: string
  conversion?: ConversionPayload
  source_items?: Record<string, unknown>[]
  error?: string
}

export interface MergedItemRow {
  node: HierarchyNode
  detail?: ClassificationDetail
  trace?: DecisionTraceRow
}
