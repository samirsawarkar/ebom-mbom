import type { ConversionPayload } from '@/types/conversion'
import {
  deriveRunStatus,
  isPushBlockedByRules,
  pushBlockedReason,
} from '@/lib/deriveRunStatus'
import type { PushPhase } from '@/hooks/useOdooPush'

export function OdooPushSection(props: {
  conversion: ConversionPayload
  token: string
  phase: PushPhase
  message: string
  onPush: () => void
  /** Explicit ERP guard codes (e.g. orphan_parent, spec_conflict). */
  erpGuardReasons?: string[]
}) {
  const rulesBlocked = isPushBlockedByRules(props.conversion)
  const guardBlocked = (props.erpGuardReasons?.length ?? 0) > 0
  const blocked = rulesBlocked || guardBlocked
  const reason = pushBlockedReason(props.conversion)
  const run = deriveRunStatus(props.conversion)

  let statusLabel = 'Ready'
  if (props.phase === 'loading') statusLabel = 'Pushing…'
  else if (props.phase === 'success') statusLabel = 'Success'
  else if (props.phase === 'failed') statusLabel = 'Failed'
  else if (blocked) statusLabel = 'Blocked'

  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4 shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10 sm:p-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-50">ERP push</h3>
          <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
            Product, assembly BOMs, and lines in Odoo via XML-RPC. Requires{' '}
            <code className="rounded bg-zinc-100 px-1 font-mono dark:bg-zinc-800">.env</code>{' '}
            and Manufacturing.
          </p>
          <p className="mt-2 text-xs text-zinc-600 dark:text-zinc-300">
            <span className="font-medium text-zinc-800 dark:text-zinc-200">Status:</span>{' '}
            <span className="text-zinc-900 dark:text-zinc-100">{statusLabel}</span>
            {run !== 'SUCCESS' && props.phase === 'idle' ? (
              <span className="ml-2 text-zinc-500 dark:text-zinc-500">(run: {run})</span>
            ) : null}
          </p>
          <p className="mt-1 text-[11px] text-zinc-400 dark:text-zinc-500">
            Primary action: toolbar <span className="font-medium">Push to Odoo</span> (same operation). The server
            keeps the last conversion in memory only (lost after restart or a successful push); the UI may still
            show your MBOM from this tab — a missing snapshot is re-synced from the grid when you push.
          </p>
          {blocked && props.phase === 'idle' ? (
            <div className="mt-3 space-y-2 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800 ring-1 ring-red-100 dark:bg-red-950/35 dark:text-red-200 dark:ring-red-900/50">
              {guardBlocked ? (
                <div>
                  <p className="font-semibold">Push blocked — resolve before ERP:</p>
                  <ul className="mt-1 list-inside list-disc font-mono text-[11px]">
                    {(props.erpGuardReasons ?? []).map((c) => (
                      <li key={c}>{c}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {rulesBlocked && reason ? <p>{reason}</p> : null}
            </div>
          ) : null}
          {props.message ? (
            <pre className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-3 font-mono text-[11px] text-zinc-800 ring-1 ring-zinc-100 dark:bg-zinc-950 dark:text-zinc-200 dark:ring-zinc-800">
              {props.message}
            </pre>
          ) : null}
        </div>
        <button
          type="button"
          disabled={blocked || props.phase === 'loading' || props.phase === 'success'}
          onClick={props.onPush}
          className="h-10 w-full shrink-0 rounded-lg border border-teal-200 bg-teal-50/50 px-5 text-sm font-semibold text-teal-900 transition-colors hover:bg-teal-100/80 disabled:cursor-not-allowed disabled:opacity-50 dark:border-teal-800 dark:bg-teal-950/40 dark:text-teal-100 dark:hover:bg-teal-950/70 lg:w-auto"
        >
          {props.phase === 'loading' ? 'Pushing…' : 'Push to Odoo'}
        </button>
      </div>
    </div>
  )
}
