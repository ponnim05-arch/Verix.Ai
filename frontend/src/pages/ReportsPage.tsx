import { deleteAll } from '../api'
import type { Stats } from '../apitypes'
import { DownloadLink } from '../components/DownloadLink'
import { DeleteAll } from '../components/DeleteAll'
import { Link } from '../components/Link'
import { TrustRibbon } from '../components/TrustRibbon'
import { LockIcon } from '../components/Icons'
import { plural, ribbonText, summaryCounts } from '../lib/fields'
import { librarySummary } from '../lib/reports'
import { useToast } from '../toast-context'
import { useWorkspace } from '../workspace-context'

function VerificationSummary({ summary, stats, capped }: { summary: ReturnType<typeof librarySummary>; stats: Stats; capped: boolean }) {
  const { documents, fields, outcome } = summary
  const clean = documents.total - documents.withOpen
  const read = stats.verified + stats.recovered + stats.needs_review
  const open: [string, number, string][] = fields
    ? [
        ['Pending verification', fields.pending, 'pending'],
        ['Needs human review', fields.needsReview, 'review'],
        ['Reviewed by you (not machine-verified)', fields.reviewed, 'reviewed'],
        ['Rejected', fields.rejected, 'rejected'],
        ...(fields.notProcessed > 0 ? [['Not processed', fields.notProcessed, 'neutral'] as [string, number, string]] : []),
      ]
    : []
  return (
    <section className="panel verification-summary" aria-labelledby="summary-title">
      <div className="summary-head">
        <h2 id="summary-title">Verification summary</h2>
        {outcome && <p className="summary-outcome">Overall outcome <span className={`chip chip-${outcome.tone}`}>{outcome.label}</span></p>}
      </div>
      <p>
        {clean} of {plural(documents.total, 'document')} {clean === 1 ? 'has' : 'have'} every field verified or recovered by rule.
        {documents.withOpen > 0 && <> {plural(documents.withOpen, 'document')} {documents.withOpen === 1 ? 'has' : 'have'} fields that still need a person.</>}
      </p>
      <p className="muted-text">
        {read} {read === 1 ? 'field' : 'fields'} read: {ribbonText(fields ?? { verified: stats.verified, recovered: stats.recovered, needsReview: stats.needs_review })}.
      </p>
      {fields ? (
        <dl className="summary-figures">
          {open.map(([name, n, kind]) => (
            <div key={name} className={`summary-figure summary-${kind}`}>
              <dt>{name}</dt>
              <dd>{n}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="muted-text">
          {capped
            ? 'The split of the fields still open is not shown because more documents need review than this page loads.'
            : 'The split of the fields still open is not shown because some documents could not be loaded.'}
        </p>
      )}
      <p className="muted-text">Failed checks are listed on each document&apos;s page; a library-wide count is not available here.</p>
    </section>
  )
}

export function ReportsPage() {
  const { loaded, stats, summaries, reviewDocs, capped, reviewed, refresh } = useWorkspace()
  const toast = useToast()
  const docs = new Map(reviewDocs.map((d) => [d.id, d]))
  const fields = stats ? stats.verified + stats.recovered + stats.needs_review : 0
  const waiting = stats ? Math.max(0, stats.needs_review - reviewed) : 0

  async function wipe() {
    const { deleted } = await deleteAll()
    await refresh()
    toast(`Deleted ${plural(deleted, 'document')} and their page images.`)
  }

  const summary = stats && stats.documents > 0 ? librarySummary(stats, summaries, reviewDocs, capped) : null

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
            <DownloadLink format="pdf">Download PDF</DownloadLink>
            <DownloadLink format="csv">Download CSV</DownloadLink>
            <DownloadLink format="json">Download JSON</DownloadLink>
          </div>
        )}
      </header>
      {summaries.length > 0 && <p className="muted-text export-note">PDF reports are generated when you ask for them, so a large library can take a few seconds. CSV and JSON carry the same figures.</p>}

      <dl className="figures">
        {totals.map(([label, value, tone]) => (
          <div key={label} className={`figure ${tone}`}>
            <dt>{label}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>
      {reviewed > 0 && <p className="muted-text figures-note">{plural(reviewed, 'field')} reviewed by you are counted apart. They are not machine-verified.</p>}

      {summary && stats && <VerificationSummary summary={summary} stats={stats} capped={capped} />}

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
                  <span className="bar-counts mono">{c.verified} / {c.recovered} / {c.pending + c.needsReview + c.reviewed + c.rejected + c.notProcessed}</span>
                  <span className="bar-reports">
                    <DownloadLink format="pdf" id={s.id} className="text-link"><span aria-hidden="true">PDF report</span><span className="visually-hidden">PDF report for {s.filename}</span></DownloadLink>
                    <DownloadLink format="json" id={s.id} className="text-link"><span aria-hidden="true">JSON</span><span className="visually-hidden">JSON for {s.filename}</span></DownloadLink>
                    <DownloadLink format="csv" id={s.id} className="text-link"><span aria-hidden="true">CSV</span><span className="visually-hidden">CSV for {s.filename}</span></DownloadLink>
                  </span>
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
