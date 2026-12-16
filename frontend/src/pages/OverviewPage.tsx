import { Link } from '../components/Link'
import { TrustRibbon } from '../components/TrustRibbon'
import { formatWhen, plural, summaryCounts } from '../lib/fields'
import { useWorkspace } from '../workspace-context'

export function OverviewPage() {
  const { loaded, error, stats, summaries, reviewDocs, pending, reviewed, capped } = useWorkspace()
  const docs = new Map(reviewDocs.map((d) => [d.id, d]))
  const total = stats?.documents ?? 0
  // stored counts do not know about reviews; reviewed fields are counted from the fetched documents
  const waiting = Math.max(0, (stats?.needs_review ?? 0) - reviewed)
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
            <TrustRibbon size="lg" verified={stats.verified} recovered={stats.recovered} needsReview={waiting} reviewed={reviewed} />
            <p className="hero-sentence">
              <span className="mono">{total}</span> {total === 1 ? 'document' : 'documents'} checked,{' '}
              <span className="mono">{stats.verified}</span> fields verified,{' '}
              <span className="mono">{stats.recovered}</span> recovered,{' '}
              <span className="mono">{waiting}</span> need a person.
            </p>
            {reviewed > 0 && (
              <p className="muted-text hero-sub">
                {plural(reviewed, 'field')} reviewed by you. They stay marked as not machine-verified.
              </p>
            )}
            <div className="hero-actions">
              <Link to={{ name: 'upload' }} className="btn btn-primary">Check an invoice</Link>
              {pending > 0 && (
                <Link to={{ name: 'review' }} className="btn btn-attention">Review {plural(pending, 'field')}{capped ? ' or more' : ''}</Link>
              )}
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
                    <TrustRibbon size="sm" {...summaryCounts(s, docs.get(s.id))} />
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
            <li>If a field fails, it tries to recover it from the source, up to 3 tries, and only keeps a new reading that a rule confirms.</li>
            <li>Anything still unproven comes to you. VERIX never guesses a value.</li>
          </ol>
        </section>
      </div>
    </>
  )
}
