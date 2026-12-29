import { useState } from 'react'
import { mayDelete, useAccount } from '../account-context'
import { deleteDocument } from '../api'
import { ConfirmAction } from '../components/ConfirmAction'
import { Filters } from '../components/Filters'
import { InvoiceTable } from '../components/InvoiceTable'
import { Link } from '../components/Link'
import { matches, NO_FILTERS } from '../lib/records'
import type { Entry } from '../lib/records'
import { useEntries } from '../lib/useEntries'
import { useToast } from '../toast-context'

const PAGE = 50

export function HistoryPage() {
  const { entries, ready, known, failed, error, refresh } = useEntries()
  const { team } = useAccount()
  const toast = useToast()
  const [filters, setFilters] = useState(NO_FILTERS)
  const [limit, setLimit] = useState(PAGE)
  const shown = entries.filter((e) => matches(e, filters))

  async function remove(e: Entry) {
    await deleteDocument(e.id)
    await refresh()
    toast(`Deleted ${e.filename}.`)
  }

  return (
    <>
      <header className="page-head page-head-row">
        <div>
          <h1>History</h1>
          <p className="lead">Every invoice {team?.space === 'organization' && team.organization?.role !== 'employee' ? 'your organization has' : 'you have'} checked. Open one to see its result.</p>
        </div>
        {entries.length > 0 && <Link to={{ name: 'upload' }} className="btn btn-primary">Check an Invoice</Link>}
      </header>

      {error && <p role="alert" className="form-error">{error}</p>}
      {failed && !error && <p role="alert" className="form-error">The results could not be loaded. Open an invoice to see its result.</p>}
      {!ready && !error && <p className="muted-text" role="status">Loading your history.</p>}
      {ready && !error && entries.length === 0 && <NoInvoices />}
      {entries.length > 0 && ready && (
        <>
          <Filters value={filters} onChange={(f) => { setFilters(f); setLimit(PAGE) }} />
          <p className="count" role="status">{shown.length} of {entries.length} {entries.length === 1 ? 'invoice' : 'invoices'}</p>
          {shown.length > 0 && (
            <InvoiceTable
              entries={shown.slice(0, limit)} known={known} showSender={team?.space === 'organization'}
              actions={(e) => mayDelete(team) && <ConfirmAction label="Delete" ariaLabel={`Delete ${e.filename}`} question={`Delete ${e.filename}?`} confirmLabel="Delete" onConfirm={() => remove(e)} />}
            />
          )}
          {shown.length === 0 && <p className="empty-row muted-text">No invoice matches. Clear the filters to see all of them.</p>}
          {shown.length > limit && <p className="more-rows"><button type="button" className="btn btn-secondary" onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, shown.length - limit)} more</button></p>}
        </>
      )}
    </>
  )
}

export function NoInvoices() {
  return (
    <div className="empty">
      <h2>No invoices yet</h2>
      <p className="muted-text">When you check an invoice, its result is kept here until you delete it.</p>
      <Link to={{ name: 'upload' }} className="btn btn-primary btn-big">Check an Invoice</Link>
    </div>
  )
}
