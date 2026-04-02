import { useMemo } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { ConflictWorkbench } from '@/components/resolve/ConflictWorkbench'
import { ResolutionConsoleProvider } from '@/contexts/ResolutionConsoleContext'
import { loadWorkspace } from '@/lib/sessionWorkspace'
import { bootstrapRowsFromConversion } from '@/lib/bootstrapRows'
import type { ConversionPayload } from '@/types/conversion'
import { cloneRows, type EbomGridRow } from '@/types/ebomGrid'

interface LocationState {
  token?: string
  conversion?: ConversionPayload
  sourceItems?: EbomGridRow[]
}

type Workspace = {
  token: string
  conversion: ConversionPayload
  sourceItems?: EbomGridRow[]
}

function readBootstrap(routerState: LocationState | null): Workspace | null {
  if (routerState?.token && routerState?.conversion) {
    return {
      token: routerState.token,
      conversion: routerState.conversion,
      sourceItems: routerState.sourceItems,
    }
  }
  const snap = loadWorkspace()
  if (!snap) return null
  return {
    token: snap.token,
    conversion: snap.conversion,
    sourceItems: snap.sourceItems,
  }
}

export function ResolvePage() {
  const location = useLocation()
  const ws = useMemo(
    () => readBootstrap(location.state as LocationState | null),
    [location.key, location.state],
  )

  const bootRows = useMemo(() => {
    if (!ws) return []
    if (ws.sourceItems?.length) return cloneRows(ws.sourceItems)
    return bootstrapRowsFromConversion(ws.conversion)
  }, [ws])

  const originalSnapshot = useMemo(() => cloneRows(bootRows), [bootRows])

  if (!ws) {
    return <Navigate to="/" replace />
  }

  return (
    <ResolutionConsoleProvider
      key={ws.token}
      token={ws.token}
      initialRows={bootRows}
      originalRows={originalSnapshot}
      initialConversion={ws.conversion}
    >
      <ConflictWorkbench token={ws.token} />
    </ResolutionConsoleProvider>
  )
}
