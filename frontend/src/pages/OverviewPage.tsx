import { Link } from '../components/Link'
import { TrustRibbon } from '../components/TrustRibbon'
import { formatWhen, summaryCounts } from '../lib/fields'
import { useWorkspace } from '../workspace-context'

export function OverviewPage() {
  const { loaded, error, stats, summaries } = useWorkspace()
  const total = stats?.documents ?? 0
  const empty = loaded && !error && total === 0

  return (
    <>
      <section className="hero" aria-labelledby="overview-title">
        <h1 id="overview-title">Overview</h1>
        {error && <p role="alert" className="form-error">{error}</p>}
        {!loaded && !error && <p className="muted-text">Loading your workspace.</p>}
        {empty && (
          <>
            <TrustRibbon size="lg" />
            <p className="hero-sentence">No invoices checked yet.</p>
            <p className="muted-text hero-sub">Upload an invoice, or run a sample, to see which fields VERIX can stand behind.</p>
            <div className="hero-actions">
              <Link to={{ name: 'upload' }} className="btn btn-primary">Check an invoice</Link>
              <Link to={{ name: 'upload' }} className="btn btn-secondary">Try a sample</Link>
            </div>
          </>
        )}
        {loaded && stats && total > 0 && (
          <>
            <TrustRibbon size="lg" {...summaryCounts(stats)} />
            <dl className="figures figures-4" role="group" aria-label="Field totals">
              <div className="figure figure-verified"><dt>Verified</dt><dd className="mono">{stats.verified}</dd></div>
              <div className="figure figure-healed"><dt>Auto-healed</dt><dd className="mono">{stats.healed}</dd></div>
              <div className="figure figure-filled"><dt>Filled</dt><dd className="mono">{stats.filled}</dd></div>
              <div className="figure figure-unrecovered"><dt>Not recoverable</dt><dd className="mono">{stats.not_recoverable}</dd></div>
            </dl>
            <p className="hero-sentence">
              <span className="mono">{total}</span> {total === 1 ? 'document' : 'documents'} checked,{' '}
              <span className="mono">{stats.verified + stats.healed + stats.filled + stats.not_recoverable}</span> fields read.
            </p>
            <div className="hero-actions">
              <Link to={{ name: 'upload' }} className="btn btn-primary">Check an invoice</Link>
            </div>
          </>
        )}
      </section>

      <div className="overview-grid">
        <section aria-labelledby="recent-title" className="panel">
          <h2 id="recent-title">Recent documents</h2>
          {summaries.length === 0 ? (
            <p className="muted-text">Nothing here yet. Your checked invoices will appear in this list.</p>
          ) : (
            <ul className="recent-list">
              {summaries.slice(0, 5).map((s) => (
                <li key={s.id}>
                  <Link to={{ name: 'doc', id: s.id }} className="recent-link">
                    <span className="recent-name">{s.filename}</span>
                    <span className="recent-when">{formatWhen(s.created_at)}</span>
                    <TrustRibbon size="sm" {...summaryCounts(s)} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {summaries.length > 5 && <p className="panel-foot"><Link to={{ name: 'library' }} className="text-link">See all {summaries.length} in the library</Link></p>}
        </section>

        <section aria-labelledby="how-title" className="panel panel-quiet">
          <h2 id="how-title">How VERIX decides</h2>
          <ol className="how-list">
            <li>It reads each field from the page and checks it against the rules that apply, such as totals adding up and a valid GSTIN.</li>
            <li>If a field fails, it heals it on its own: it re-reads the source, calculates what the verified numbers imply, or fills vendor details from your earlier documents. Every filled value is labelled.</li>
            <li>Anything it cannot prove is marked not recoverable, with the reason. VERIX never guesses a value.</li>
          </ol>
        </section>
      </div>
    </>
  )
}
