import { useEffect, useState } from 'react'
import { ApiError, getDocument, POLL_LIMIT_MS, POLL_MS } from '../api'
import type { DocumentResult } from '../types'

export const MAX_FAILED_POLLS = 5

export const isWorking = (doc: Pick<DocumentResult, 'processing'> | null): boolean =>
  doc?.processing === 'queued' || doc?.processing === 'running'

// A request the server answered with a client error will not get better by asking again.
const worthRetrying = (e: unknown) => !(e instanceof ApiError) || e.status === 0 || e.status >= 500

// Reads a document and, while the agent is still working on it (queued or running), asks again every second. It stops
// when the job is done or failed, after a few failed requests in a row, after the time limit, and when the page goes away.
export function useJob(id: string | null): { doc: DocumentResult | null; error: string | null } {
  const [state, setState] = useState<{ id: string | null; doc: DocumentResult | null; error: string | null }>({ id: null, doc: null, error: null })

  useEffect(() => {
    if (id === null) return
    let live = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    const deadline = Date.now() + POLL_LIMIT_MS
    const stop = (error: string) => live && setState((s) => ({ id, doc: s.id === id ? s.doc : null, error }))

    const poll = async () => {
      try {
        const doc = await getDocument(id)
        if (!live) return
        failures = 0
        setState({ id, doc, error: null })
        if (!isWorking(doc)) return
        if (Date.now() > deadline) {
          setState({ id, doc, error: 'Reading is taking too long. Check the library in a moment.' })
          return
        }
      } catch (e) {
        if (!live) return
        const message = e instanceof Error ? e.message : 'Could not load the document.'
        failures += 1
        if (!worthRetrying(e) || failures >= MAX_FAILED_POLLS) return stop(message)
      }
      timer = setTimeout(() => void poll(), POLL_MS)
    }
    void poll()
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [id])

  // a result left over from another id is never shown
  return state.id === id ? { doc: state.doc, error: state.error } : { doc: null, error: null }
}
