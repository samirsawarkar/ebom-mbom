import type { ConversionPayload } from '@/types/conversion'

function Card({
  label,
  value,
  sub,
}: {
  label: string
  value: string | number
  sub?: string
}) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4 shadow-sm ring-1 ring-black/[0.03] dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/[0.06]">
      <div className="text-2xl font-bold tabular-nums tracking-tight text-zinc-900 dark:text-zinc-50">
        {value}
      </div>
      <div className="mt-1 text-xs font-medium uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
        {label}
      </div>
      {sub ? (
        <p className="mt-0.5 text-xs text-zinc-400 dark:text-zinc-500">{sub}</p>
      ) : null}
    </div>
  )
}

export function SummaryCards({ conversion }: { conversion: ConversionPayload }) {
  const s = conversion.mbom.summary
  const acc = conversion.classification_report?.accuracy_pct
  const accuracy =
    typeof acc === 'number' ? acc : acc != null ? Number(acc) : null
  const conflicts = conversion.normalization_report?.conflicts ?? []
  const rejected = conversion.rejected_items ?? []

  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5 lg:gap-4">
      <Card label="Total components" value={s.total_components} />
      <Card label="Assemblies" value={s.total_assemblies} />
      <Card
        label="True accuracy"
        value={accuracy != null && !Number.isNaN(accuracy) ? `${accuracy}%` : '—'}
        sub="Classification report"
      />
      <Card label="Conflicts" value={conflicts.length} sub="Normalization" />
      <Card label="Rejected items" value={rejected.length} sub="Quarantine" />
    </div>
  )
}
