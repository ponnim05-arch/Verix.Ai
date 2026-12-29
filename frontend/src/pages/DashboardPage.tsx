import { useMemo, useState } from 'react'
import { maySeeAudit, useAccount } from '../account-context'
import type { Verdict } from '../apitypes'
import { Filters } from '../components/Filters'
import { InvoiceTable } from '../components/InvoiceTable'
import { Link } from '../components/Link'
import { TrendChart } from '../components/TrendChart'
import { VERDICT_ORDER, VERDICTS } from '../lib/authenticity'
import { matches, NO_FILTERS, periodsOf } from '../lib/records'
import type { Entry } from '../lib/records'
import { useEntries } from '../lib/useEntries'
import { NoInvoices } from './HistoryPage'

const RECENT = 8

// Counts of the stored results, after the filters. There are no example numbers: an empty workspace has an empty dashboard.
export function DashboardPage() {
  const { entries, ready, known, failed, error } = useEntries()
  const { team } = useAccount()
  const [filters, setFilters] = useState(NO_FILTERS)
  const shown = useMemo(() => entries.filter((e) => e.result && matches(e, filters)), [entries, filters])
  const waiting = shown.filter((e) => e.result!.review === 'waiting')
  const trend = useMemo(() => periodsOf(shown), [shown])
  const checked = entries.filter((e) => e.result).length

  return (
    <>
      <header className="page-head page-head-row">
        <div><h1>Dashboard</h1><p className="lead">Counted from the invoices you have checked.</p></div>
        {maySeeAudit(team) && <Link to={{ name: 'audit' }} className="btn btn-secondary">Audit trail</Link>}
      </header>
      {error && <p role="alert" className="form-error">{error}</p>}
      {failed && !error && <p role="alert" className="form-error">The results could not be loaded. Try again in a moment.</p>}
      {!ready && !error && <p className="muted-text" role="status">Loading the dashboard.</p>}
      {ready && !error && !failed && checked === 0 && <NoInvoices />}
      {known && checked > 0 && (
        <>
          <Filters value={filters} onChange={setFilters} />
          {shown.length === 0 ? <p className="empty-row muted-text">No invoice matches. Clear the filters to see all of them.</p> : (
            <>
              <div className="dash-top">
                <section aria-labelledby="results-title">
                  <h2 id="results-title">Results</h2>
                  <p className="dash-total"><strong>{shown.length}</strong> {shown.length === 1 ? 'invoice' : 'invoices'} analyzed</p>
                  <Distribution entries={shown} chosen={filters.verdict} onChoose={(v) => setFilters({ ...filters, verdict: filters.verdict === v ? 'all' : v })} />
                </section>
                <section aria-labelledby="trend-title">
                  <h2 id="trend-title">Checked per {trend.unit}</h2>
                  <TrendChart {...trend} />
                </section>
              </div>
              {waiting.length > 0 && (
                <section className="dash-section" aria-labelledby="waiting-title">
                  <h2 id="waiting-title">Waiting for review</h2>
                  <InvoiceTable entries={waiting.slice(0, RECENT)} known showSender={team?.space === 'organization'} />
                </section>
              )}
              <section className="dash-section" aria-labelledby="recent-title">
                <div className="page-head-row"><h2 id="recent-title">Recent activity</h2><Link to={{ name: 'history' }} className="text-link">See all in History</Link></div>
                <InvoiceTable entries={shown.slice(0, RECENT)} known showSender={team?.space === 'organization'} />
              </section>
            </>
          )}
        </>
      )}
    </>
  )
}

function Distribution({ entries, chosen, onChoose }: { entries: Entry[]; chosen: Verdict | 'all'; onChoose: (v: Verdict) => void }) {
  const counts = VERDICT_ORDER.map((v) => ({ v, n: entries.filter((e) => e.result!.verdict === v).length }))
  return (
    <ul className="dist">
      {counts.map(({ v, n }) => (
        <li key={v}>
          <button type="button" aria-pressed={chosen === v} disabled={n === 0 && chosen !== v} title="Show only these" onClick={() => onChoose(v)}>
            <span className="dist-name"><i className={`dot verdict-${VERDICTS[v].tone}`} aria-hidden="true" />{VERDICTS[v].label}</span>{' '}
            <span className="dist-count"><strong>{n}</strong> {Math.round((n / entries.length) * 100)}%</span>
            <span className="dist-bar" aria-hidden="true"><i style={{ width: `${(n / entries.length) * 100}%` }} /></span>
          </button>
        </li>
      ))}
    </ul>
  )
}
