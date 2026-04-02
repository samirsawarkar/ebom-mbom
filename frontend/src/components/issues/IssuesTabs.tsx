import { useState } from 'react'
import type { ConversionPayload } from '@/types/conversion'
import { ConflictsTable } from '@/components/issues/ConflictsTable'
import { RejectedItemsPanel } from '@/components/issues/RejectedItemsPanel'
import type { IgnoredConflictsApi } from '@/hooks/useIgnoredConflicts'

type Tab = 'conflicts' | 'rejected'

export function IssuesTabs(props: {
  conversion: ConversionPayload
  conflictActions: IgnoredConflictsApi
}) {
  const [tab, setTab] = useState<Tab>('conflicts')
  const conflicts = props.conversion.normalization_report?.conflicts ?? []
  const rejected = props.conversion.rejected_items ?? []

  return (
    <div className="rounded-lg border border-zinc-200 bg-white shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10">
      <div className="flex border-b border-zinc-200 dark:border-zinc-800">
        <button
          type="button"
          className={`px-4 py-2.5 text-xs font-semibold transition-colors ${
            tab === 'conflicts'
              ? 'border-b-2 border-teal-700 text-teal-800 dark:border-teal-500 dark:text-teal-300'
              : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
          }`}
          onClick={() => setTab('conflicts')}
        >
          Conflicts ({conflicts.length})
        </button>
        <button
          type="button"
          className={`px-4 py-2.5 text-xs font-semibold transition-colors ${
            tab === 'rejected'
              ? 'border-b-2 border-teal-700 text-teal-800 dark:border-teal-500 dark:text-teal-300'
              : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
          }`}
          onClick={() => setTab('rejected')}
        >
          Rejected ({rejected.length})
        </button>
      </div>
      <div className="p-4">
        {tab === 'conflicts' ? (
          <ConflictsTable
            conflicts={conflicts}
            ignored={props.conflictActions.ignored}
            fixLater={props.conflictActions.fixLater}
            onIgnore={props.conflictActions.ignore}
            onFixLater={props.conflictActions.markFixLater}
          />
        ) : (
          <RejectedItemsPanel items={rejected} />
        )}
      </div>
    </div>
  )
}
