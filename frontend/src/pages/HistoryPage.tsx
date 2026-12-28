import { useEffect, useState } from 'react'
import { deleteDocument, listAuthenticity } from '../api'
import type { DocumentSummary, Verdict, VerdictSummary } from '../apitypes'
import { ConfirmAction } from '../components/ConfirmAction'
import { Link } from '../components/Link'
import { VerdictChip } from '../components/VerdictChip'
import { VERDICT_ORDER, VERDICTS } from '../lib/authenticity'
import { formatWhen } from '../lib/fields'
import { useToast } from '../toast-context'
import { useWorkspace } from '../workspace-context'

export function HistoryPage() {
  const { loaded, error, summaries, refresh } = useWorkspace()
  const toast = useToast()
  const [verdicts, setVerdicts] = useState<Map<string, VerdictSummary> | null>(null)
  const [failed, setFailed] = useState(false)
  const [query, setQuery] = useState('')
  const [only, setOnly] = useState<Verdict | 'all'>('all')

  useEffect(() => {
    let live = true
    listAuthenticity()
      .then((rows) => {
        if (!live) return
        setVerdicts(new Map(rows.map((r) => [r.id, r])))
        setFailed(false)
      })
      .catch(() => live && setFailed(true))
    return () => {
      live = false
    }
  }, [summaries])

  const words = query.trim().toLowerCase()
  const shown = [...summaries]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .filter((s) => s.filename.toLowerCase().includes(words) && (only === 'all' || verdicts?.get(s.id)?.verdict === only))

  async function remove(s: DocumentSummary) {
    await deleteDocument(s.id)
    await refresh()
    toast(`Deleted ${s.filename}.`)
  }

  return (
    <div className="history">
      <header className="page-head page-head-row">
        <div>
          <h1>History</h1>
          <p className="lead">Every invoice you have checked.</p>
        </div>
        {summaries.length > 0 && <Link to={{ name: 'upload' }} className="btn btn-primary">Check Invoice</Link>}
      </header>

      {error && <p role="alert" className="form-error">{error}</p>}
      {failed && !error && <p role="alert" className="form-error">The results could not be loaded. Open an invoice to see its result.</p>}
      {!loaded && !error && <p className="muted-text" role="status">Loading your history.</p>}
      {loaded && !error && summaries.length === 0 && (
        <div className="empty">
          <h2>No invoices yet</h2>
          <p className="muted-text">When you check an invoice, its result is kept here until you delete it.</p>
          <Link to={{ name: 'upload' }} className="btn btn-primary btn-big">Check Your Invoice</Link>
        </div>
      )}

      {summaries.length > 0 && (
        <>
          <div className="history-tools">
            <div className="field-inline">
              <label htmlFor="history-search">Search by file name</label>
              <input id="history-search" className="input" type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
            <div className="field-inline">
              <label htmlFor="history-result">Show</label>
              <select id="history-result" className="input" value={only} onChange={(e) => setOnly(e.target.value as Verdict | 'all')}>
                <option value="all">All results</option>
                {VERDICT_ORDER.map((v) => <option key={v} value={v}>{VERDICTS[v].label}</option>)}
              </select>
            </div>
          </div>
          <ul className="history-list">
            {shown.map((s) => (
              <li key={s.id}>
                <Link to={{ name: 'doc', id: s.id }} className="history-link">
                  <span className="history-name">{s.filename}</span>
                  <span className="history-when">{formatWhen(s.created_at)}</span>
                </Link>
                <span className="history-result"><Result summary={s} verdict={verdicts?.get(s.id)?.verdict} known={verdicts !== null} /></span>
                <ConfirmAction label="Delete" ariaLabel={`Delete ${s.filename}`} question={`Delete ${s.filename}?`} confirmLabel="Delete" onConfirm={() => remove(s)} />
              </li>
            ))}
          </ul>
          {shown.length === 0 && <p className="empty-row muted-text">No invoice matches. Clear the search or choose All results.</p>}
        </>
      )}
    </div>
  )
}

function Result({ summary, verdict, known }: { summary: DocumentSummary; verdict?: Verdict; known: boolean }) {
  if (verdict) return <VerdictChip verdict={verdict} />
  if (summary.processing === 'queued' || summary.processing === 'running') return <span className="chip chip-neutral">Checking now</span>
  if (summary.processing === 'failed') return <span className="chip chip-neutral">Could not be read</span>
  return known ? <span className="chip chip-neutral">Not checked for editing</span> : null
}
