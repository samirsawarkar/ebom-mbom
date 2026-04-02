import { useMemo, type ReactNode } from 'react'
import type { ConversionPayload, HierarchyNode } from '@/types/conversion'
import { buildMetadataMaps, warningsForItem } from '@/lib/mergeItemMetadata'

function Section({
  title,
  children,
}: {
  title: string
  children: ReactNode
}) {
  return (
    <section className="border-b border-zinc-100 pb-3 last:border-0 last:pb-0 dark:border-zinc-800">
      <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
        {title}
      </h3>
      <div className="space-y-1.5 text-sm text-zinc-800 dark:text-zinc-200">
        {children}
      </div>
    </section>
  )
}

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="grid grid-cols-[7rem_1fr] gap-2 text-xs">
      <span className="text-zinc-500 dark:text-zinc-400">{label}</span>
      <span className="font-medium text-zinc-900 dark:text-zinc-100">
        {value ?? '—'}
      </span>
    </div>
  )
}

export function ItemDetailsPanel(props: {
  conversion: ConversionPayload
  node: HierarchyNode | null
  isRoot: boolean
}) {
  const { detailsByCode, traceByCode } = useMemo(
    () => buildMetadataMaps(props.conversion),
    [props.conversion],
  )

  if (!props.node) {
    return (
      <div className="flex h-full min-h-[200px] items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 p-6 text-center text-sm text-zinc-500 ring-1 ring-black/5 dark:border-zinc-700 dark:bg-zinc-900/30 dark:text-zinc-400 dark:ring-white/10">
        Select a row in the tree to view details.
      </div>
    )
  }

  const code = props.node.item_code.trim()
  const detail = detailsByCode.get(code)
  const trace = traceByCode.get(code)
  const conflicts = (props.conversion.normalization_report?.conflicts ?? []).filter(
    (c) => (c.item_code ?? '').trim() === code,
  )
  const warns = warningsForItem(code, props.conversion.generation_warnings)

  const mergedFrom = props.node.merge_source_items ?? trace?.decision_trace.merged_from
  const mergeType = props.node.merge_type ?? trace?.decision_trace.merge_type

  return (
    <div className="flex h-full flex-col rounded-lg border border-zinc-200 bg-white shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10">
      <div className="border-b border-zinc-100 px-4 py-3 dark:border-zinc-800">
        <h2 className="font-mono text-sm font-semibold text-zinc-900 dark:text-zinc-50">
          {props.node.item_code}
        </h2>
        <p className="text-xs text-zinc-600 dark:text-zinc-400">
          {props.node.description}
        </p>
      </div>
      <div className="flex-1 space-y-4 overflow-auto p-4">
        <Section title="Item">
          <Row label="Qty / unit" value={`${props.node.qty ?? '—'} ${props.node.unit ?? ''}`} />
          <Row label="Category" value={props.node.category || '—'} />
          <Row label="Parent" value={props.node.parent ?? trace?.decision_trace.final_parent ?? '—'} />
        </Section>

        {!props.isRoot ? (
          <>
            <Section title="Normalization">
              <Row
                label="Merged from"
                value={
                  Array.isArray(mergedFrom) && mergedFrom.length > 0
                    ? `${mergedFrom.length} source(s)`
                    : trace?.decision_trace.normalized
                      ? 'Yes'
                      : '—'
                }
              />
              <Row label="Merge type" value={mergeType ?? '—'} />
              {props.node.resolution_confidence != null ? (
                <Row label="Resolution conf." value={String(props.node.resolution_confidence)} />
              ) : null}
            </Section>

            <Section title="Classification">
              <Row label="Assembly" value={props.node.assembly_code ?? detail?.assembly ?? '—'} />
              <Row label="Confidence" value={detail?.confidence ?? trace?.decision_trace.confidence ?? '—'} />
              <Row label="Reason" value={detail?.reason ?? '—'} />
            </Section>

            <Section title="Transformation">
              <Row label="Phantom" value={detail?.is_phantom ? 'Yes' : 'No'} />
              <Row label="Consumable" value={detail?.is_consumable ? 'Yes' : 'No'} />
              <Row
                label="Applied"
                value={(detail?.transformation_applied ?? trace?.decision_trace.transformation ?? []).join(', ') || '—'}
              />
            </Section>

            <Section title="Validation">
              {conflicts.length > 0 ? (
                <ul className="list-inside list-disc text-xs text-amber-900 dark:text-amber-200/90">
                  {conflicts.map((c, i) => (
                    <li key={i}>
                      {c.reason_label ?? c.reason} ({c.severity})
                    </li>
                  ))}
                </ul>
              ) : null}
              {warns.length > 0 ? (
                <ul className="list-inside list-disc text-xs text-red-800 dark:text-red-300">
                  {warns.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              ) : null}
              {conflicts.length === 0 && warns.length === 0 ? (
                <p className="text-xs text-zinc-500 dark:text-zinc-400">No issues for this item.</p>
              ) : null}
            </Section>
          </>
        ) : (
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Final product line — expand the tree to inspect assemblies and components.
          </p>
        )}
      </div>
    </div>
  )
}
