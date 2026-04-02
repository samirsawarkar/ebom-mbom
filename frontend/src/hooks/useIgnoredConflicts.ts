import { useCallback, useState } from 'react'

export interface IgnoredConflictsApi {
  ignored: Set<number>
  fixLater: Set<number>
  ignore: (index: number) => void
  markFixLater: (index: number) => void
  clearAction: (index: number) => void
}

export function useIgnoredConflicts(): IgnoredConflictsApi {
  const [ignored, setIgnored] = useState<Set<number>>(() => new Set())
  const [fixLater, setFixLater] = useState<Set<number>>(() => new Set())

  const ignore = useCallback((index: number) => {
    setIgnored((s) => new Set(s).add(index))
    setFixLater((s) => {
      const n = new Set(s)
      n.delete(index)
      return n
    })
  }, [])

  const markFixLater = useCallback((index: number) => {
    setFixLater((s) => new Set(s).add(index))
    setIgnored((s) => {
      const n = new Set(s)
      n.delete(index)
      return n
    })
  }, [])

  const clearAction = useCallback((index: number) => {
    setIgnored((s) => {
      const n = new Set(s)
      n.delete(index)
      return n
    })
    setFixLater((s) => {
      const n = new Set(s)
      n.delete(index)
      return n
    })
  }, [])

  return { ignored, fixLater, ignore, markFixLater, clearAction }
}
