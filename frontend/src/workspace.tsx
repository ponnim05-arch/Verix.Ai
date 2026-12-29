import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, getStats, listDocuments } from './api'
import type { DocumentSummary, Stats } from './apitypes'
import { newestFirst } from './lib/library'
import { WorkspaceContext } from './workspace-context'
import type { WorkspaceState } from './workspace-context'

interface Snapshot {
  loaded: boolean
  error: string | null
  summaries: DocumentSummary[]
  stats: Stats | null
}

const START: Snapshot = { loaded: false, error: null, summaries: [], stats: null }

// The library and its stored totals.
async function loadWorkspace(): Promise<Snapshot> {
  const [list, stats] = await Promise.all([
    listDocuments(),
    // an employee of an organization sees only their own invoices, so not the totals of all of them
    getStats().catch((e: unknown) => { if (e instanceof ApiError && e.status === 403) return null; throw e }),
  ])
  return { loaded: true, error: null, summaries: [...list].sort(newestFirst), stats }
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [snap, setSnap] = useState<Snapshot>(START)
  const latest = useRef(0)

  const refresh = useCallback(async () => {
    const ticket = ++latest.current
    const next = await loadWorkspace().catch((e: unknown) => ({
      error: e instanceof Error ? e.message : 'Could not load your workspace.',
    }))
    if (ticket !== latest.current) return // a newer refresh is in charge
    setSnap((current) => ({ ...current, loaded: true, ...next }))
  }, [])

  useEffect(() => {
    let live = true
    loadWorkspace()
      .catch((e: unknown) => ({ error: e instanceof Error ? e.message : 'Could not load your workspace.' }))
      .then((next) => {
        if (live && latest.current === 0) setSnap((current) => ({ ...current, loaded: true, ...next }))
      })
    return () => {
      live = false
    }
  }, [])

  const value = useMemo<WorkspaceState>(() => ({ ...snap, refresh }), [snap, refresh])

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}
