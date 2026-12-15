import { useCallback, useEffect, useRef, useState } from 'react'
import { getDocument, recoverDocument, ApiError } from '../api'
import { loadSettings } from '../settings'
import type { DocumentResult } from '../types'
import { recoveryError, recoveryOutcome } from './recovery'
import type { OutcomeKind } from './recovery'

export interface RecoveryNote {
  docId: string
  kind: OutcomeKind | 'error'
  message: string
  target: string | null // the field that was retried; null for the whole document
}

export interface RecoveryControl {
  running: boolean
  target: string | null // the field being retried right now; null while the whole document runs
  elapsed: number // whole seconds since the request left; the server reports no real progress, so none is shown
  note: RecoveryNote | null
  run: (fields?: string[]) => Promise<void>
}

interface Options {
  doc: DocumentResult
  onResult: (next: DocumentResult) => void // the server's document replaces the one on screen
  onSettled?: (note: RecoveryNote) => void
}

// One recovery request at a time for the whole page. The ref guard answers a second call made in the same tick, which a
// disabled button alone cannot (state has not re-rendered yet).
export function useRecovery({ doc, onResult, onSettled }: Options): RecoveryControl {
  const busy = useRef(false)
  const live = useRef({ doc, onResult, onSettled })
  const [running, setRunning] = useState<{ target: string | null; startedAt: number } | null>(null)
  const [now, setNow] = useState(0)
  const [note, setNote] = useState<RecoveryNote | null>(null)

  useEffect(() => {
    live.current = { doc, onResult, onSettled }
  })
  useEffect(() => {
    if (!running) return
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [running])

  const run = useCallback(async (fields?: string[]) => {
    if (busy.current) return
    busy.current = true
    const before = live.current.doc
    const target = fields && fields.length === 1 ? fields[0] : null
    const startedAt = Date.now()
    setNow(startedAt)
    setRunning({ target, startedAt })
    setNote(null)
    let next: RecoveryNote
    try {
      const response = await recoverDocument(before.id, fields, loadSettings())
      if (response.result.id === live.current.doc.id) live.current.onResult(response.result)
      const outcome = recoveryOutcome(before, response)
      next = { docId: before.id, kind: outcome.kind, message: outcome.message, target }
    } catch (e) {
      next = { docId: before.id, kind: 'error', message: recoveryError(e), target }
      if (e instanceof ApiError && e.status === 409) {
        // another recovery or change got there first: show the server's version, never a guess
        void getDocument(before.id).then((d) => { if (d.id === live.current.doc.id) live.current.onResult(d) }, () => {})
      }
    } finally {
      busy.current = false
      setRunning(null)
    }
    setNote(next)
    live.current.onSettled?.(next)
  }, [])

  const elapsed = running ? Math.max(0, Math.floor((Math.max(now, running.startedAt) - running.startedAt) / 1000)) : 0
  return { running: running !== null, target: running?.target ?? null, elapsed, note, run }
}
