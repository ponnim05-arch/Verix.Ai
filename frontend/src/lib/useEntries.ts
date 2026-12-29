import { useEffect, useMemo, useState } from 'react'
import { listAuthenticity } from '../api'
import type { VerdictSummary } from '../apitypes'
import { useWorkspace } from '../workspace-context'
import { entriesOf } from './records'

// Every invoice of the workspace with its result. `failed` means the results are missing, not that there are none.
export function useEntries() {
  const { loaded, error, summaries, refresh } = useWorkspace()
  const [results, setResults] = useState<VerdictSummary[] | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let live = true
    listAuthenticity()
      .then((rows) => { if (live) { setResults(rows); setFailed(false) } })
      .catch(() => live && setFailed(true))
    return () => { live = false }
  }, [summaries])
  const entries = useMemo(() => entriesOf(summaries, results ?? []), [summaries, results])
  return { entries, ready: loaded && (results !== null || failed), known: results !== null, failed, error, refresh }
}
