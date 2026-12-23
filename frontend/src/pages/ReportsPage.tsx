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

function VerificationSummary({ summary, stats }: { summary: ReturnType<typeof librarySummary>; stats: Stats }) {
  const { documents, fields, outcome } = summary
  const clean = documents.total - documents.withOpen
  const read = stats.verified + stats.healed + stats.filled + stats.not_recoverable
  const open: [string, number, string][] = [
    ['Filled (calculated or from history)', fields.filled, 'filled'],
    ['Not recoverable', fields.notRecoverable, 'unrecovered'],
  ]
  return (
    <section className="panel verification-summary" aria-labelledby="summary-title">
      <div className="summary-head">
        <h2 id="summary-title">Verification summary</h2>
        {outcome && <p className="summary-outcome">Overall outcome <span className={`chip chip-${outcome.tone}`}>{outcome.label}</span></p>}
      </div>
      <p>
        {clean} of {plural(documents.total, 'document')} {clean === 1 ? 'has' : 'have'} no field left unrecovered.
        {documents.withOpen > 0 && <> {plural(documents.withOpen, 'document')} {documents.withOpen === 1 ? 'has' : 'have'} fields VERIX could not recover.</>}
      </p>
      <p className="muted-text">
        {read} {read === 1 ? 'field' : 'fields'} read: {ribbonText(fields)}.
      </p>
      <dl className="summary-figures">
        {open.map(([name, n, kind]) => (
          <div key={name} className={`summary-figure summary-${kind}`}>
            <dt>{name}</dt>
            <dd>{n}</dd>
          </div>
        ))}
      </dl>
      <p className="muted-text">Failed checks are listed on each document&apos;s page; a library-wide count is not available here.</p>
    </section>
  )
}

export function ReportsPage() {
  const { loaded, stats, summaries, refresh } = useWorkspace()
  const toast = useToast()
  const fields = stats ? stats.verified + stats.healed + stats.filled + stats.not_recoverable : 0

  async function wipe() {
    const { deleted } = await deleteAll()
    await refresh()
    toast(`Deleted ${plural(deleted, 'document')} and their page images.`)
  }

  const summary = stats && stats.documents > 0 ? librarySummary(stats, summaries) : null

  const totals: [string, number, string][] = [
    ['Documents', stats?.documents ?? 0, ''],
    ['Fields read', fields, ''],
    ['Verified', stats?.verified ?? 0, 'figure-verified'],
    ['Auto-healed', stats?.healed ?? 0, 'figure-healed'],
    ['Filled', stats?.filled ?? 0, 'figure-filled'],
    ['Not recoverable', stats?.not_recoverable ?? 0, 'figure-unrecovered'],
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
      <p className="muted-text export-note">
        JSON, CSV and PDF reports contain the completed data. Every value the agent calculated is labelled derived, every value taken from your
        earlier documents is labelled filled from history, and fields it could not recover are listed with the reason.
        {summaries.length > 0 && ' PDF reports are generated when you ask for them, so a large library can take a few seconds.'}
      </p>

      <dl className="figures">
        {totals.map(([label, value, tone]) => (
          <div key={label} className={`figure ${tone}`}>
            <dt>{label}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>

      {summary && stats && <VerificationSummary summary={summary} stats={stats} />}

      <section className="panel" aria-labelledby="per-doc-title">
        <h2 id="per-doc-title">Each document</h2>
        {loaded && summaries.length === 0 ? (
          <p className="muted-text">Nothing to report yet. <Link to={{ name: 'upload' }} className="text-link">Check an invoice</Link> to get started.</p>
        ) : (
          <ul className="bar-list">
            {summaries.map((s) => {
              const c = summaryCounts(s)
              return (
                <li key={s.id}>
                  <Link to={{ name: 'doc', id: s.id }} className="bar-name">{s.filename}</Link>
                  <TrustRibbon size="md" {...c} />
                  <span className="bar-counts mono">{c.verified} / {c.healed} / {c.filled} / {c.notRecoverable}</span>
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
          <span><i className="swatch seg-healed" /> Auto-healed</span>
          <span><i className="swatch seg-filled" /> Filled</span>
          <span><i className="swatch seg-unrecovered" /> Not recoverable</span>
          <span className="muted-text">Counts read verified / auto-healed / filled / not recoverable.</span>
        </p>
      </section>

      <section className="panel privacy" aria-labelledby="privacy-title">
        <h2 id="privacy-title"><LockIcon /> Privacy</h2>
        <p>
          Stored filenames, extracted results and page images are encrypted with AES-256-GCM before they are written to disk.
          Your documents belong to this browser&apos;s workspace, or to your account when you are signed in: another visitor
          cannot list or open them. Without an account, clearing your browser cookies ends your access to them.
        </p>
        <DeleteAll onDelete={wipe} />
      </section>
    </>
  )
}
