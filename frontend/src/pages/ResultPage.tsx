import { useEffect, useRef, useState } from 'react'
import { mayDelete, useAccount } from '../account-context'
import { ApiError, authenticityReportUrl, deleteDocument, evidencePackUrl, getAuthenticity, imageUrl } from '../api'
import type { Authenticity } from '../apitypes'
import { AnalysisView } from '../components/AnalysisView'
import { ConfirmAction } from '../components/ConfirmAction'
import { DownloadLink } from '../components/DownloadLink'
import { EvidenceSections } from '../components/EvidenceSections'
import { AlertIcon, InfoIcon, SaveIcon, SearchIcon, ShieldIcon } from '../components/Icons'
import { KeyFindings } from '../components/KeyFindings'
import { Link } from '../components/Link'
import { RegionViewer } from '../components/RegionViewer'
import { ReviewPanel } from '../components/ReviewPanel'
import { marksOf, VERDICTS } from '../lib/authenticity'
import { formatWhen } from '../lib/fields'
import { detailsOf, MEANING, moreDetailsOf, nextSteps } from '../lib/plain'
import { isWorking, useJob } from '../lib/useJob'
import { navigate } from '../router'
import { useToast } from '../toast-context'
import type { DocumentResult } from '../types'
import { useWorkspace } from '../workspace-context'

type State = { status: 'loading' } | { status: 'missing' | 'failed'; message: string } | { status: 'ready'; report: Authenticity }

// The result of one check in plain words. Everything VERIX did, field by field, is on the details page.
export function ResultPage({ docId }: { docId: string }) {
  const { doc, error } = useJob(docId)
  const { refresh } = useWorkspace()
  const wasWorking = useRef(false)
  const working = isWorking(doc)

  useEffect(() => {
    if (working) wasWorking.current = true
    else if (wasWorking.current && doc) {
      wasWorking.current = false
      void refresh()
    }
  }, [working, doc, refresh])

  if (error && !doc) {
    return (
      <div className="narrow">
        <h1>This result could not be opened</h1>
        <p role="alert" className="form-error">{error}</p>
        <p><Link to={{ name: 'history' }} className="text-link">Go to History</Link></p>
      </div>
    )
  }
  if (!doc) return <p className="muted-text" role="status">Loading the result.</p>
  if (working) return <><AnalysisView doc={doc} />{error && <p role="alert" className="form-error analysis-error">{error}</p>}</>
  if (doc.processing === 'failed') return <FailedView doc={doc} />
  return <Result key={doc.id} doc={doc} />
}

function FailedView({ doc }: { doc: DocumentResult }) {
  return (
    <div className="narrow">
      <header className="page-head"><h1>We could not read this invoice</h1><p className="muted-text">{doc.filename}</p></header>
      <AnalysisView doc={doc} />
      <p className="result-actions">
        <Link to={{ name: 'upload' }} className="btn btn-primary">Try another file</Link>
        <DeleteResult doc={doc} />
      </p>
    </div>
  )
}

function DeleteResult({ doc }: { doc: DocumentResult }) {
  const { refresh } = useWorkspace()
  const { team } = useAccount()
  const toast = useToast()
  const remove = async () => {
    await deleteDocument(doc.id)
    await refresh()
    toast('Result deleted.')
    navigate({ name: 'history' })
  }
  if (!mayDelete(team)) return null
  return <ConfirmAction label="Delete result" question="Delete this result and its page image?" confirmLabel="Delete" onConfirm={remove} />
}

function Result({ doc }: { doc: DocumentResult }) {
  const [state, setState] = useState<State>({ status: 'loading' })
  useEffect(() => {
    let live = true
    getAuthenticity(doc.id)
      .then((report) => live && setState({ status: 'ready', report }))
      .catch((e: Error) => live && setState({ status: e instanceof ApiError && e.status === 404 ? 'missing' : 'failed', message: e.message }))
    return () => {
      live = false
    }
  }, [doc.id])

  if (state.status === 'loading') return <p className="muted-text" role="status">Loading the result.</p>
  return (
    <>
      <p className="crumb"><Link to={{ name: 'history' }} className="text-link">History</Link></p>
      {state.status === 'ready' ? <Verdict doc={doc} report={state.report} /> : (
        <>
          <section className="banner banner-unverified" aria-labelledby="result-title">
            <InfoIcon size={40} />
            <div>
              <h1 id="result-title">No result for this invoice</h1>
              <p className="banner-text">{state.status === 'missing' ? state.message : `The result could not be loaded. ${state.message}`}</p>
              <p className="banner-file">{doc.filename}</p>
            </div>
          </section>
          <Details doc={doc} />
        </>
      )}
      <footer className="result-foot">
        <Link to={{ name: 'details', id: doc.id }} className="text-link">See how each value was read</Link>
        <DeleteResult doc={doc} />
      </footer>
    </>
  )
}

function Verdict({ doc, report }: { doc: DocumentResult; report: Authenticity }) {
  const { label, tone } = VERDICTS[report.verdict]
  const { summary, caution } = MEANING[report.verdict]
  const marks = marksOf(report.findings)
  const [selected, setSelected] = useState<number | null>(marks[0]?.number ?? null)
  const page = useRef<HTMLElement>(null)
  const BannerIcon = tone === 'genuine' ? ShieldIcon : tone === 'unverified' ? SearchIcon : AlertIcon

  const showOnPage = (n: number) => {
    setSelected(n)
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    page.current?.scrollIntoView?.({ block: 'start', behavior: quiet ? 'auto' : 'smooth' })
  }

  return (
    <>
      <section className={`banner banner-${tone}`} aria-labelledby="result-title">
        <BannerIcon size={44} />
        <div>
          <h1 id="result-title">{label}</h1>
          <p className="banner-text">{summary} {caution}</p>
          <p className="banner-file"><strong>{doc.filename}</strong>, checked {formatWhen(report.analysed_at)}</p>
        </div>
        <DownloadLink format="pdf" url={authenticityReportUrl(doc.id)} className="btn btn-primary"><SaveIcon /> Download Report</DownloadLink>
      </section>

      <div className="result-grid">
        <section ref={page} className="card result-page" aria-labelledby="page-title">
          <h2 id="page-title">Your invoice</h2>
          <RegionViewer imageUrl={imageUrl(doc.id)} marks={marks} selected={selected} onSelect={setSelected} />
          {marks.length > 0 ? (
            <ol className="mark-list">
              {marks.map((m) => (
                <li key={m.number} className={`finding-${m.strength}`}>
                  <button type="button" aria-pressed={selected === m.number} onClick={() => setSelected(m.number)}><span className="finding-number">{m.number}</span>{m.title}</button>
                </li>
              ))}
            </ol>
          ) : <p className="card-note">No place on the page was marked.</p>}
        </section>

        <div className="result-side">
          <section className="card" aria-labelledby="why-title">
            <h2 id="why-title">Why did VERIX give this result?</h2>
            <p>{report.headline}</p>
            <ul className="plain-list">{report.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          </section>
          <section className="card" aria-labelledby="next-title">
            <h2 id="next-title">What should you do next?</h2>
            <ol className="next-steps">{nextSteps(report).map((s) => <li key={s}>{s}</li>)}</ol>
          </section>
          <section className="card" aria-labelledby="findings-title">
            <h2 id="findings-title">Key findings</h2>
            <KeyFindings report={report} />
          </section>
        </div>
      </div>

      <section className="all-evidence" aria-labelledby="evidence-title">
        <div className="evidence-head">
          <div>
            <h2 id="evidence-title">Detailed evidence</h2>
            <p className="muted-text">Open a section to see what was checked, what came out and what the check cannot do.</p>
          </div>
          <DownloadLink format="zip" url={evidencePackUrl(doc.id)}>Download evidence files</DownloadLink>
        </div>
        <EvidenceSections docId={doc.id} report={report} selected={selected} onSelect={showOnPage} />
      </section>

      <div className="result-grid result-low">
        <Details doc={doc} />
        <ReviewPanel docId={doc.id} />
      </div>

      <details className="limits">
        <summary>Automated checks show risk. They cannot prove on their own that an invoice is real or fake.</summary>
        <ul className="plain-list">{report.limits.map((l) => <li key={l}>{l}</li>)}</ul>
      </details>
    </>
  )
}

function Details({ doc }: { doc: DocumentResult }) {
  return (
    <section className="card" aria-labelledby="details-title">
      <h2 id="details-title">Invoice details</h2>
      <p className="card-sub">Read automatically. Compare them with the invoice.</p>
      <dl className="invoice-details">
        {[...detailsOf(doc.fields), ...moreDetailsOf(doc.details)].map((d) => (
          <div key={d.name}>
            <dt>{d.name}</dt>
            <dd className={d.state === 'unsure' ? 'unsure' : undefined}>
              {d.value ?? <span className="unread">{d.state === 'missing' ? 'Not found on the page' : 'Could not be read'}</span>}
              {d.note && <small>{d.note}</small>}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
