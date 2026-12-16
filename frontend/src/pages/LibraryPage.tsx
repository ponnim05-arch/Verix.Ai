import { useState } from 'react'
import { deleteDocument, exportUrl } from '../api'
import type { DocumentSummary } from '../apitypes'
import { ConfirmAction } from '../components/ConfirmAction'
import { Link } from '../components/Link'
import { TrustRibbon } from '../components/TrustRibbon'
import { formatWhen, summaryCounts } from '../lib/fields'
import { filterDocuments } from '../lib/library'
import type { Filter } from '../lib/library'
import { navigate } from '../router'
import { useToast } from '../toast-context'
import { useWorkspace } from '../workspace-context'

const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'complete', label: 'Complete' },
  { id: 'healed', label: 'Has auto-healed' },
  { id: 'filled', label: 'Has filled' },
  { id: 'not_recoverable', label: 'Has not recoverable' },
  { id: 'processing', label: 'Processing' },
]

export function LibraryPage() {
  const { loaded, error, summaries, refresh } = useWorkspace()
  const toast = useToast()
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [newest, setNewest] = useState(true)
  const shown = filterDocuments(summaries, query, filter, newest)

  async function remove(s: DocumentSummary) {
    await deleteDocument(s.id)
    await refresh()
    toast(`Deleted ${s.filename}.`)
  }

  return (
    <>
      <header className="page-head page-head-row">
        <div>
          <h1>Library</h1>
          <p className="muted-text">Every invoice you have checked in this workspace.</p>
        </div>
        {summaries.length > 0 && (
          <div className="head-actions" role="group" aria-label="Export all documents">
            <a className="btn btn-secondary" href={exportUrl('csv')} download>Export all CSV</a>
            <a className="btn btn-secondary" href={exportUrl('json')} download>Export all JSON</a>
          </div>
        )}
      </header>

      {error && <p role="alert" className="form-error">{error}</p>}
      {loaded && !error && summaries.length === 0 ? (
        <div className="empty">
          <h2>Your library is empty</h2>
          <p className="muted-text">Checked invoices are kept here, encrypted, until you delete them.</p>
          <Link to={{ name: 'upload' }} className="btn btn-primary">Check an invoice</Link>
        </div>
      ) : (
        <>
          <div className="toolbar">
            <div className="field-inline">
              <label htmlFor="library-search">Search by filename</label>
              <input id="library-search" className="input" type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
            <div className="chips" role="group" aria-label="Filter documents">
              {FILTERS.map((f) => (
                <button key={f.id} type="button" className="chip-btn" aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>{f.label}</button>
              ))}
            </div>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col" aria-sort={newest ? 'descending' : 'ascending'}>
                    <button type="button" className="sort-btn" onClick={() => setNewest(!newest)}>
                      Checked, {newest ? 'newest first' : 'oldest first'}
                    </button>
                  </th>
                  <th scope="col">Trust</th>
                  <th scope="col" className="col-actions"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {shown.map((s) => {
                  const counts = summaryCounts(s)
                  return (
                    <tr key={s.id} className="row-link" onClick={() => navigate({ name: 'doc', id: s.id })}>
                      <td className="cell-name">
                        <Link to={{ name: 'doc', id: s.id }} className="doc-link" onClick={(e) => e.stopPropagation()}>{s.filename}</Link>
                      </td>
                      <td className="cell-when">{formatWhen(s.created_at)}</td>
                      <td className="cell-trust">
                        <TrustRibbon size="sm" {...counts} />
                        <span className="counts-text">
                          {s.processing === 'queued' || s.processing === 'running' ? 'Processing, ' : ''}{counts.verified} verified, {counts.healed} auto-healed, {counts.filled} filled, {counts.notRecoverable} not recoverable
                        </span>
                      </td>
                      <td className="col-actions" onClick={(e) => e.stopPropagation()}>
                        <ConfirmAction label="Delete" ariaLabel={`Delete ${s.filename}`} question={`Delete ${s.filename}?`} confirmLabel="Delete" onConfirm={() => remove(s)} />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {shown.length === 0 && <p className="empty-row muted-text">No documents match. Clear the search or choose All.</p>}
          </div>
        </>
      )}
    </>
  )
}
