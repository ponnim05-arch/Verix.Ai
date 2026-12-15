import { deleteAll, exportUrl } from '../api'
import { DeleteAll } from '../components/DeleteAll'
import { Link } from '../components/Link'
import { TrustRibbon } from '../components/TrustRibbon'
import { LockIcon } from '../components/Icons'
import { plural, summaryCounts } from '../lib/fields'
import { useToast } from '../toast-context'
import { useWorkspace } from '../workspace-context'

export function ReportsPage() {
  const { loaded, stats, summaries, reviewDocs, reviewed, refresh } = useWorkspace()
  const toast = useToast()
  const docs = new Map(reviewDocs.map((d) => [d.id, d]))
  const fields = stats ? stats.verified + stats.recovered + stats.needs_review : 0
  const waiting = stats ? Math.max(0, stats.needs_review - reviewed) : 0

  async function wipe() {
    const { deleted } = await deleteAll()
    await refresh()
    toast(`Deleted ${plural(deleted, 'document')} and their page images.`)
  }

  const totals: [string, number, string][] = [
    ['Documents', stats?.documents ?? 0, ''],
    ['Fields read', fields, ''],
    ['Verified', stats?.verified ?? 0, 'figure-verified'],
    ['Recovered', stats?.recovered ?? 0, 'figure-recovered'],
    ['Need a person', waiting, 'figure-review'],
  ]

  return (
    <>
      <header className="page-head page-head-row">
        <div>
          <h1>Reports</h1>
          <p className="muted-text">How much of your workspace VERIX could stand behind.</p>
        </div>
        {summaries.length > 0 && (
          <div className="head-actions" role="group" aria-label="Download reports">
            <a className="btn btn-secondary" href={exportUrl('csv')} download>Download CSV</a>
            <a className="btn btn-secondary" href={exportUrl('json')} download>Download JSON</a>
          </div>
        )}
      </header>

      <dl className="figures">
        {totals.map(([label, value, tone]) => (
          <div key={label} className={`figure ${tone}`}>
            <dt>{label}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>
      {reviewed > 0 && <p className="muted-text figures-note">{plural(reviewed, 'field')} reviewed by you are counted apart. They are not machine-verified.</p>}

      <section className="panel" aria-labelledby="per-doc-title">
        <h2 id="per-doc-title">Each document</h2>
        {loaded && summaries.length === 0 ? (
          <p className="muted-text">Nothing to report yet. <Link to={{ name: 'upload' }} className="text-link">Check an invoice</Link> to get started.</p>
        ) : (
          <ul className="bar-list">
            {summaries.map((s) => {
              const c = summaryCounts(s, docs.get(s.id))
              return (
                <li key={s.id}>
                  <Link to={{ name: 'doc', id: s.id }} className="bar-name">{s.filename}</Link>
                  <TrustRibbon size="md" {...c} />
                  <span className="bar-counts mono">{c.verified} / {c.recovered} / {c.needsReview + c.reviewed}</span>
                </li>
              )
            })}
          </ul>
        )}
        <p className="legend">
          <span><i className="swatch seg-verified" /> Verified</span>
          <span><i className="swatch seg-recovered" /> Recovered</span>
          <span><i className="swatch seg-needs-review" /> Needs review</span>
          <span><i className="swatch seg-reviewed" /> Reviewed by you</span>
          <span className="muted-text">Counts read verified / recovered / needs review.</span>
        </p>
      </section>

      <section className="panel privacy" aria-labelledby="privacy-title">
        <h2 id="privacy-title"><LockIcon /> Privacy</h2>
        <p>
          Stored filenames, extracted results and page images are encrypted with AES-256-GCM before they are written to disk.
          Your documents belong to this browser&apos;s workspace: another visitor cannot list or open them, and clearing your
          browser cookies ends your access to them.
        </p>
        <DeleteAll onDelete={wipe} />
      </section>
    </>
  )
}
