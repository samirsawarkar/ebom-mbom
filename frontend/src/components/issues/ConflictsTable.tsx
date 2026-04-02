import type { NormalizationConflict } from '@/types/conversion'

function severityRowClass(sev: string) {
  if (sev === 'HIGH')
    return 'bg-red-50/80 dark:bg-red-950/35'
  if (sev === 'MEDIUM')
    return 'bg-orange-50/80 dark:bg-orange-950/30'
  if (sev === 'LOW')
    return 'bg-amber-50/80 dark:bg-amber-950/25'
  return 'bg-zinc-50 dark:bg-zinc-800/40'
}

export function ConflictsTable(props: {
  conflicts: NormalizationConflict[]
  ignored: Set<number>
  fixLater: Set<number>
  onIgnore: (index: number) => void
  onFixLater: (index: number) => void
}) {
  if (props.conflicts.length === 0) {
    return (
      <p className="py-6 text-center text-sm text-zinc-500 dark:text-zinc-400">
        No normalization conflicts.
      </p>
    )
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-xs">
        <thead>
          <tr className="border-b border-zinc-200 text-[10px] font-semibold uppercase tracking-wide text-zinc-500 dark:border-zinc-700 dark:text-zinc-400">
            <th className="py-2 pr-3">Item code</th>
            <th className="py-2 pr-3">Issue</th>
            <th className="py-2 pr-3">Severity</th>
            <th className="py-2">Action</th>
          </tr>
        </thead>
        <tbody>
          {props.conflicts.map((c, index) => {
            if (props.ignored.has(index)) return null
            const sev = String(c.severity)
            return (
              <tr
                key={index}
                className={`border-b border-zinc-100 dark:border-zinc-800 ${severityRowClass(sev)}`}
              >
                <td className="py-2 pr-3 font-mono font-medium text-zinc-900 dark:text-zinc-100">
                  {c.item_code}
                </td>
                <td className="max-w-[240px] py-2 pr-3 text-zinc-700 dark:text-zinc-300">
                  {c.reason_label ?? c.reason ?? c.issue}
                </td>
                <td className="py-2 pr-3 font-semibold text-zinc-800 dark:text-zinc-200">
                  {sev}
                </td>
                <td className="py-2">
                  <div className="flex flex-wrap gap-1">
                    <button
                      type="button"
                      className="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[10px] font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-600 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-zinc-700"
                      onClick={() => props.onIgnore(index)}
                    >
                      Ignore
                    </button>
                    <button
                      type="button"
                      className="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[10px] font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-600 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-zinc-700"
                      onClick={() => props.onFixLater(index)}
                    >
                      Fix later
                    </button>
                    {props.fixLater.has(index) ? (
                      <span className="rounded bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-900 dark:bg-amber-950/50 dark:text-amber-200">
                        Fix later
                      </span>
                    ) : null}
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
