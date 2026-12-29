import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, getDocument, POLL_LIMIT_MS, POLL_MS, uploadDocument } from './api'
import type { Section } from './apitypes'
import { BatchContext } from './batch-context'
import type { BatchItem } from './batch-context'
import { checkFile } from './lib/upload'
import { isWorking, MAX_FAILED_POLLS } from './lib/useJob'

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

// Follows one document until its job ends. A few failed requests in a row are waited out (a free server naps).
async function finished(id: string): Promise<'done' | 'failed'> {
  const deadline = Date.now() + POLL_LIMIT_MS
  let failures = 0
  while (Date.now() < deadline) {
    try {
      const doc = await getDocument(id)
      failures = 0
      if (!isWorking(doc)) return doc.processing === 'failed' ? 'failed' : 'done'
    } catch (e) {
      failures += 1
      if (failures >= MAX_FAILED_POLLS) throw e
    }
    await pause(POLL_MS)
  }
  throw new Error('Reading is taking too long. Check the list in a moment.')
}

// Several files, one after another: the server reads one at a time on a small host. It lives above the pages, so
// moving to another page of the app does not stop it.
export function BatchProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<BatchItem[]>([])
  const [finishedCount, setFinishedCount] = useState(0)
  const queue = useRef<{ key: number; file: File; section?: Section }[]>([])
  const running = useRef(false)
  const nextKey = useRef(1)

  const work = useCallback(async () => {
    if (running.current) return
    running.current = true
    const mark = (key: number, change: Partial<BatchItem>) => setItems((all) => all.map((i) => (i.key === key ? { ...i, ...change } : i)))
    for (let job = queue.current.shift(); job; job = queue.current.shift()) {
      const { key, file, section } = job
      try {
        let id: string | null = null
        while (id === null) {
          mark(key, { state: 'reading', note: undefined })
          try {
            id = (await uploadDocument(file, section)).id
          } catch (e) {
            if (!(e instanceof ApiError) || e.status !== 429) throw e
            mark(key, { state: 'waiting', note: 'Waiting for the server.' })
            await pause(Math.max(e.retryAfter, 5) * 1000)
          }
        }
        mark(key, { id })
        const outcome = await finished(id)
        mark(key, outcome === 'done' ? { state: 'done' } : { state: 'failed', note: 'The document could not be read.' })
      } catch (e) {
        mark(key, { state: 'failed', note: e instanceof Error ? e.message : 'Upload failed.' })
        if (e instanceof ApiError && e.status === 409) {
          // no room left: the rest would fail the same way
          for (const rest of queue.current.splice(0)) mark(rest.key, { state: 'failed', note: 'Not uploaded: there is no room left.' })
        }
      }
      setFinishedCount((n) => n + 1)
    }
    running.current = false
  }, [])

  const add = useCallback((files: File[], section?: Section) => {
    const added = files.map((file) => ({ file, section, key: nextKey.current++, problem: checkFile(file) }))
    setItems((all) => [
      ...all.filter((i) => i.state === 'waiting' || i.state === 'reading'),
      ...added.map((a): BatchItem => ({
        key: a.key, name: a.file.name, section, state: a.problem ? 'failed' : 'waiting', note: a.problem ?? undefined,
      })),
    ])
    queue.current.push(...added.filter((a) => !a.problem))
    void work()
  }, [work])

  const busy = items.some((i) => i.state === 'waiting' || i.state === 'reading')
  useEffect(() => {
    if (!busy) return
    const ask = (e: BeforeUnloadEvent) => e.preventDefault() // closing the tab would lose the files still waiting
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [busy])

  const value = useMemo(() => ({ items, busy, finished: finishedCount, add }), [items, busy, finishedCount, add])
  return <BatchContext.Provider value={value}>{children}</BatchContext.Provider>
}
