import { Link } from 'react-router-dom'
import { BRAND } from '@/lib/brand'

export function BrandWordmark() {
  return (
    <Link
      to="/"
      className="group flex shrink-0 flex-col sm:border-r sm:pr-6 sm:dark:border-zinc-700"
    >
      <span className="font-display text-[15px] font-semibold leading-tight tracking-tight">
        <span className="text-teal-800 dark:text-teal-400">{BRAND.short}</span>
        <span className="text-zinc-800 dark:text-zinc-100"> PLM</span>
      </span>
      <span className="mt-0.5 text-[10px] font-medium uppercase tracking-[0.12em] text-zinc-400 dark:text-zinc-500">
        {BRAND.module}
      </span>
    </Link>
  )
}
