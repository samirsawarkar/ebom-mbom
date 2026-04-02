import { useRef } from 'react'
import { Play, Send, Upload } from 'lucide-react'
import type { RunUiStatus } from '@/lib/deriveRunStatus'
import { BrandWordmark } from '@/components/shell/BrandWordmark'
import { ThemeToggle } from '@/components/shell/ThemeToggle'

const badgeStyles: Record<RunUiStatus, string> = {
  SUCCESS:
    'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-800',
  PARTIAL:
    'bg-amber-50 text-amber-900 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-200 dark:ring-amber-800',
  BLOCKED:
    'bg-red-50 text-red-800 ring-1 ring-red-200 dark:bg-red-950/40 dark:text-red-300 dark:ring-red-900',
}

const actionBtnBase =
  'inline-flex h-9 shrink-0 items-center gap-2 rounded-md px-3 text-xs font-medium transition-colors'
const actionBtnSecondary =
  `${actionBtnBase} border border-transparent bg-transparent text-zinc-700 hover:bg-zinc-100 dark:text-zinc-200 dark:hover:bg-zinc-700/80`
const actionBtnPrimary =
  `${actionBtnBase} bg-teal-700 text-white hover:bg-teal-800 disabled:opacity-50 dark:bg-teal-600 dark:hover:bg-teal-500`

function ToolbarDivider() {
  return (
    <span
      className="mx-0.5 hidden h-6 w-px shrink-0 bg-zinc-200 sm:block dark:bg-zinc-600"
      aria-hidden
    />
  )
}

export function TopBar(props: {
  productCode: string
  productName: string
  runStatus?: RunUiStatus
  uploadMode?: boolean
  showWorkspaceActions?: boolean
  onUploadSelectFile?: (file: File) => void
  onRunConversionClick?: () => void
  runConversionDisabled?: boolean
  onPushClick?: () => void
  pushDisabled?: boolean
  hidePush?: boolean
}) {
  const fileRef = useRef<HTMLInputElement>(null)

  return (
    <header className="sticky top-0 z-30 border-b border-zinc-200/90 bg-white/90 shadow-sm backdrop-blur-md dark:border-zinc-800/90 dark:bg-zinc-950/90">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-4 px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-6 sm:px-6 sm:py-3">
        <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-start sm:gap-8">
          <BrandWordmark />
          <div className="min-w-0 flex-1 border-t border-zinc-200/80 pt-3 sm:border-t-0 sm:border-l sm:pl-8 sm:pt-0 dark:border-zinc-800">
            <div className="flex flex-wrap items-center gap-2 sm:gap-3">
              <span className="truncate font-mono text-sm font-semibold text-zinc-900 dark:text-zinc-50">
                {props.productCode}
              </span>
              {props.uploadMode ? (
                <span className="inline-flex shrink-0 rounded-md bg-teal-50 px-2 py-0.5 text-xs font-semibold text-teal-900 ring-1 ring-teal-200/80 dark:bg-teal-950/50 dark:text-teal-300 dark:ring-teal-800">
                  READY
                </span>
              ) : props.runStatus ? (
                <span
                  className={`inline-flex shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold ${badgeStyles[props.runStatus]}`}
                >
                  {props.runStatus}
                </span>
              ) : null}
            </div>
            <p className="mt-0.5 truncate text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
              {props.productName}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 sm:shrink-0 sm:gap-3">
          {props.showWorkspaceActions ? (
            <>
              <input
                ref={fileRef}
                type="file"
                accept=".csv,.json"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) props.onUploadSelectFile?.(f)
                  e.target.value = ''
                }}
              />
              <div className="flex w-full flex-col rounded-lg border border-zinc-200/90 bg-white/80 p-1 shadow-sm ring-1 ring-zinc-950/5 dark:border-zinc-700 dark:bg-zinc-900/80 dark:ring-white/10 sm:w-auto sm:flex-row sm:items-center">
                <div className="flex flex-1 flex-wrap items-stretch gap-0.5 sm:flex-none sm:gap-0">
                  <button
                    type="button"
                    onClick={() => fileRef.current?.click()}
                    className={`${actionBtnSecondary} flex-1 justify-center sm:flex-none`}
                  >
                    <Upload className="h-3.5 w-3.5 shrink-0 opacity-80" aria-hidden />
                    <span>Upload EBOM</span>
                  </button>
                  <ToolbarDivider />
                  <button
                    type="button"
                    disabled={props.runConversionDisabled}
                    onClick={() => props.onRunConversionClick?.()}
                    className={`${actionBtnSecondary} flex-1 justify-center sm:flex-none disabled:cursor-not-allowed disabled:opacity-45`}
                  >
                    <Play className="h-3.5 w-3.5 shrink-0 opacity-80" aria-hidden />
                    <span>Run conversion</span>
                  </button>
                  {props.hidePush ? null : (
                    <>
                      <ToolbarDivider />
                      <button
                        type="button"
                        disabled={props.pushDisabled}
                        onClick={() => props.onPushClick?.()}
                        className={`${actionBtnPrimary} flex-1 justify-center px-4 font-semibold sm:flex-none`}
                      >
                        <Send className="h-3.5 w-3.5 shrink-0 opacity-90" aria-hidden />
                        <span>Push to Odoo</span>
                      </button>
                    </>
                  )}
                </div>
              </div>
            </>
          ) : null}
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}
