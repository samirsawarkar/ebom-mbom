import type { RejectedItem } from '@/types/conversion'

export function RejectedItemsPanel({ items }: { items: RejectedItem[] }) {
  if (items.length === 0) {
    return (
      <p className="py-6 text-center text-sm text-zinc-500 dark:text-zinc-400">
        No rejected rows.
      </p>
    )
  }

  return (
    <div>
      <p className="mb-3 text-sm font-medium text-zinc-800 dark:text-zinc-200">
        These items were excluded from processing.
      </p>
      <ul className="divide-y divide-zinc-100 rounded-md border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-700">
        {items.map((r, i) => (
          <li
            key={i}
            className="flex flex-col gap-0.5 px-3 py-2 text-xs sm:flex-row sm:items-center sm:gap-4"
          >
            <span className="font-mono font-semibold text-zinc-900 dark:text-zinc-100">
              {r.item_code || '—'}
            </span>
            <span className="flex-1 text-zinc-600 dark:text-zinc-400">{r.description}</span>
            <span className="shrink-0 text-red-700 dark:text-red-400">{r.reason}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
