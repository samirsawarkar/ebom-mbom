export function TreeIndent({ depth }: { depth: number }) {
  if (depth <= 0) return null
  return (
    <div className="flex shrink-0" aria-hidden>
      {Array.from({ length: depth }, (_, i) => (
        <div
          key={i}
          className="flex w-5 shrink-0 justify-center border-l border-zinc-200 dark:border-zinc-600"
        />
      ))}
    </div>
  )
}
