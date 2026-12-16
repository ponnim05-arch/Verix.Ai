import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { getDocument, getStats, listDocuments } from './api'
import type { DocumentSummary, Stats } from './apitypes'
import { isReviewed, needsPerson } from './lib/fields'
import { newestFirst } from './lib/library'
import type { DocumentResult } from './types'
import { MAX_REVIEW_DOCS, WorkspaceContext } from './workspace-context'
import type { WorkspaceState } from './workspace-context'

const FETCH_AT_ONCE = 6

interface Snapshot {
  loaded: boolean
  error: string | null
  summaries: DocumentSummary[]
  stats: Stats | null
  reviewDocs: DocumentResult[]
  capped: boolean
}

const START: Snapshot = { loaded: false, error: null, summaries: [], stats: null, reviewDocs: [], capped: false }

async function inBatches<T, R>(items: T[], work: (item: T) => Promise<R>): Promise<R[]> {
  const out: R[] = []
  for (let i = 0; i < items.length; i += FETCH_AT_ONCE) {
    out.push(...(await Promise.all(items.slice(i, i + FETCH_AT_ONCE).map(work))))
  }
  return out
}

// The library, its totals, and the documents that still hold fields for a person (capped).
async function loadWorkspace(): Promise<Snapshot> {
  const [list, stats] = await Promise.all([listDocuments(), getStats()])
  const summaries = [...list].sort(newestFirst)
  const wanted = summaries.filter((s) => s.needs_review > 0)
  const docs = await inBatches(wanted.slice(0, MAX_REVIEW_DOCS), (s) => getDocument(s.id).catch(() => null))
  return {
    loaded: true,
    error: null,
    summaries,
    stats,
    reviewDocs: docs.filter((d): d is DocumentResult => d !== null),
    capped: wanted.length > MAX_REVIEW_DOCS,
  }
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

  const applyDocument = useCallback((doc: DocumentResult) => {
    setSnap((current) => ({ ...current, reviewDocs: current.reviewDocs.map((d) => (d.id === doc.id ? doc : d)) }))
  }, [])

  const value = useMemo<WorkspaceState>(() => {
    const totals = snap.reviewDocs.reduce(
      (sum, d) => {
        // the same split the queue uses: waiting for a person (including a pending suggestion) and already reviewed
        return { pending: sum.pending + d.fields.filter(needsPerson).length, reviewed: sum.reviewed + d.fields.filter(isReviewed).length }
      },
      { pending: 0, reviewed: 0 },
    )
    return { ...snap, ...totals, refresh, applyDocument }
  }, [snap, refresh, applyDocument])

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}
