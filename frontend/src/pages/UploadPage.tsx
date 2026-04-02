import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronRight, FileSpreadsheet, Play } from 'lucide-react'
import { AppShell } from '@/layouts/AppShell'
import { TopBar } from '@/components/shell/TopBar'
import { BRAND } from '@/lib/brand'
import { convertEbomFile } from '@/lib/api'
import { persistWorkspace } from '@/lib/sessionWorkspace'
import { sourceItemsToRows } from '@/types/ebomGrid'

const STEPS = [
  { step: '1', label: 'Upload', hint: 'CSV / JSON' },
  { step: '2', label: 'Convert', hint: 'Classify & tree' },
  { step: '3', label: 'ERP', hint: 'Odoo push' },
] as const

export function UploadPage() {
  const navigate = useNavigate()
  const [file, setFile] = useState<File | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function runConvert(f: File) {
    setBusy(true)
    setErr(null)
    const r = await convertEbomFile(f)
    setBusy(false)
    if (!r.ok || !r.token || !r.conversion) {
      setErr(r.error ?? 'Conversion failed')
      return
    }
    const sourceItems = r.source_items?.length
      ? sourceItemsToRows(r.source_items as Record<string, unknown>[])
      : undefined
    persistWorkspace(r.token, r.conversion, sourceItems)
    navigate('/mbom', {
      state: { token: r.token, conversion: r.conversion, sourceItems },
    })
  }

  return (
    <AppShell>
      <TopBar
        productCode="Import"
        productName={BRAND.workspaceHint}
        uploadMode
        showWorkspaceActions
        onUploadSelectFile={(f) => {
          setFile(f)
          setErr(null)
        }}
        onRunConversionClick={() => {
          if (file) void runConvert(file)
        }}
        runConversionDisabled={!file || busy}
        hidePush
      />
      <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-8 sm:px-6 lg:py-10">
        <nav aria-label="Workflow" className="mb-8">
          <ol className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:gap-2">
            {STEPS.map((s, i) => (
              <li key={s.step} className="flex items-center gap-2">
                <div className="flex min-w-0 flex-1 items-center gap-3 rounded-lg border border-zinc-200/90 bg-white/70 px-3 py-2.5 shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900/60 dark:ring-white/10 sm:flex-none sm:px-4">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-teal-700 font-display text-sm font-semibold text-white dark:bg-teal-600">
                    {s.step}
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                      {s.label}
                    </p>
                    <p className="text-[11px] text-zinc-500 dark:text-zinc-400">{s.hint}</p>
                  </div>
                </div>
                {i < STEPS.length - 1 ? (
                  <ChevronRight
                    className="hidden h-5 w-5 shrink-0 text-zinc-300 dark:text-zinc-600 sm:block"
                    aria-hidden
                  />
                ) : null}
              </li>
            ))}
          </ol>
        </nav>

        <div className="overflow-hidden rounded-2xl border border-zinc-200/90 bg-white shadow-md ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900 dark:ring-white/10">
          <div className="border-b border-zinc-100 bg-gradient-to-r from-teal-50/90 to-zinc-50/50 px-6 py-4 dark:border-zinc-800 dark:from-teal-950/40 dark:to-zinc-900/80 sm:px-8">
            <p className="font-display text-xs font-semibold uppercase tracking-[0.14em] text-teal-800 dark:text-teal-400">
              {BRAND.name}
            </p>
            <h1 className="mt-1 font-display text-xl font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">
              Upload engineering BOM
            </h1>
            <p className="mt-1 max-w-xl text-sm text-zinc-600 dark:text-zinc-400">
              {BRAND.tagline}. Files are processed in your session — no separate login for this
              workspace.
            </p>
          </div>

          <div className="p-6 sm:p-8">
            <div className="flex items-start gap-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-teal-100 dark:bg-teal-950/60">
                <FileSpreadsheet
                  className="h-5 w-5 text-teal-800 dark:text-teal-400"
                  aria-hidden
                />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                  Source file
                </h2>
                <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                  Drag and drop or browse. Same formats as the header shortcut.
                </p>
              </div>
            </div>

            {err ? (
              <div
                className="mt-5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
                role="alert"
              >
                {err}
              </div>
            ) : null}

            <label className="mt-5 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-zinc-200 bg-zinc-50/40 px-6 py-14 text-center transition-colors hover:border-teal-300 hover:bg-teal-50/20 dark:border-zinc-600 dark:bg-zinc-800/20 dark:hover:border-teal-700 dark:hover:bg-teal-950/20">
              <span className="text-sm font-medium text-zinc-800 dark:text-zinc-200">
                {file ? file.name : 'Drop a file here or click to browse'}
              </span>
              <span className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                Accepted: .csv, .json
              </span>
              <input
                type="file"
                accept=".csv,.json"
                className="sr-only"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) {
                    setFile(f)
                    setErr(null)
                  }
                }}
              />
            </label>

            <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              {file ? (
                <p className="truncate text-xs text-zinc-500 dark:text-zinc-400">
                  Selected:{' '}
                  <span className="font-mono font-medium text-zinc-700 dark:text-zinc-300">
                    {file.name}
                  </span>
                </p>
              ) : (
                <p className="text-xs text-zinc-400 dark:text-zinc-500">
                  Header <strong className="font-medium text-zinc-600 dark:text-zinc-400">Upload EBOM</strong>{' '}
                  or the zone above.
                </p>
              )}
              <button
                type="button"
                disabled={!file || busy}
                onClick={() => file && void runConvert(file)}
                className="inline-flex h-11 w-full shrink-0 items-center justify-center gap-2 rounded-xl bg-teal-700 px-6 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-45 sm:w-auto sm:min-w-[220px] dark:bg-teal-600 dark:hover:bg-teal-500"
              >
                <Play className="h-4 w-4" aria-hidden />
                {busy ? 'Converting…' : 'Run conversion'}
              </button>
            </div>
          </div>
        </div>

        <div className="mt-6 rounded-2xl border border-zinc-200/90 bg-white/90 p-5 text-xs text-zinc-600 shadow-sm ring-1 ring-black/5 dark:border-zinc-800 dark:bg-zinc-900/80 dark:text-zinc-400 dark:ring-white/10">
          <p className="font-display text-[11px] font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-500">
            Expected CSV header
          </p>
          <pre className="mt-2 overflow-auto rounded-lg bg-zinc-950 px-3 py-2.5 font-mono text-[11px] text-teal-100/95 dark:bg-black/40">
            item_code,description,qty,unit,category
          </pre>
        </div>

        <p className="mt-8 text-center text-[11px] text-zinc-400 dark:text-zinc-600">
          {BRAND.name} · {BRAND.module}
        </p>
      </main>
    </AppShell>
  )
}
