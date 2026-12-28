import { useEffect, useRef, useState } from 'react'
import { ApiError, authenticityReportUrl, deleteDocument, evidenceUrl, getAuthenticity, imageUrl } from '../api'
import type { Authenticity, Finding } from '../apitypes'
import { AnalysisView } from '../components/AnalysisView'
import { ConfirmAction } from '../components/ConfirmAction'
import { DownloadLink } from '../components/DownloadLink'
import { FindingChange } from '../components/FindingChange'
import { AlertIcon, CheckIcon, EyeIcon, InfoIcon, SaveIcon, SearchIcon, ShieldIcon } from '../components/Icons'
import { Link } from '../components/Link'
import { RegionViewer } from '../components/RegionViewer'
import { marksOf, VERDICTS } from '../lib/authenticity'
import { formatWhen } from '../lib/fields'
import { detailsOf, MEANING, nextSteps, rowsOf } from '../lib/plain'
import type { Mood } from '../lib/plain'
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
  const toast = useToast()
  const remove = async () => {
    await deleteDocument(doc.id)
    await refresh()
    toast('Result deleted.')
    navigate({ name: 'history' })
  }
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
        <Link to={{ name: 'details', id: doc.id }} className="text-link">See full details</Link>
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
  const [open, setOpen] = useState(false)
  const evidence = useRef<HTMLElement>(null)
  const BannerIcon = tone === 'genuine' ? ShieldIcon : tone === 'unverified' ? SearchIcon : AlertIcon

  useEffect(() => {
    if (!open) return
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    evidence.current?.scrollIntoView?.({ block: 'start', behavior: quiet ? 'auto' : 'smooth' })
  }, [open])

  return (
    <>
      <section className={`banner banner-${tone}`} aria-labelledby="result-title">
        <BannerIcon size={48} />
        <div>
          <h1 id="result-title">{label}</h1>
          <p className="banner-text">{summary} {caution}</p>
          <p className="banner-file">{doc.filename}, checked {formatWhen(report.analysed_at)}</p>
        </div>
      </section>

      <div className="result-grid">
        <div className="result-side result-page">
          <section className="card" aria-label="Your invoice">
            <RegionViewer imageUrl={imageUrl(doc.id)} marks={marks} selected={selected} onSelect={(n) => { setSelected(n); setOpen(true) }} />
            <p className="card-note">{marks.length > 0 ? 'The marked places need your attention.' : 'No place on the page was marked.'}</p>
          </section>
          <Details doc={doc} />
        </div>
        <div className="result-side">
          <section className="card" aria-labelledby="findings-title">
            <h2 id="findings-title">Key findings</h2>
            <ul className="key-findings">
              {rowsOf(report).map((r) => (
                <li key={r.name} className={`key key-${r.mood}`}>
                  <div><strong>{r.name}</strong><p>{r.text}</p></div>
                  <MoodIcon mood={r.mood} />
                </li>
              ))}
            </ul>
            <div className="result-actions">
              <button type="button" className="btn btn-primary" aria-expanded={open} aria-controls="evidence" onClick={() => setOpen(!open)}>
                <EyeIcon /> {open ? 'Hide Evidence' : 'View Evidence'}
              </button>
              <DownloadLink format="pdf" url={authenticityReportUrl(doc.id)}><SaveIcon /> Download Report</DownloadLink>
            </div>
          </section>
          <section id="evidence" ref={evidence} className="card evidence-card" aria-labelledby="evidence-title" hidden={!open}>
            <h2 id="evidence-title">Evidence</h2>
            <Evidence docId={doc.id} report={report} selected={selected} onSelect={setSelected} />
          </section>
          <section className="card" aria-labelledby="next-title">
            <h2 id="next-title">What to do next</h2>
            <ol className="next-steps">{nextSteps(report).map((s) => <li key={s}>{s}</li>)}</ol>
          </section>
        </div>
      </div>

      <p className="result-limit"><InfoIcon /> <span>Automated checks show risk. They cannot prove on their own that an invoice is real or fake.</span></p>
    </>
  )
}

const MOODS: Record<Mood, string> = { ok: 'No problem found', alarm: 'Problem found', caution: 'Needs a closer look', unknown: 'Not confirmed' }

function MoodIcon({ mood }: { mood: Mood }) {
  return (
    <span className="key-icon" role="img" aria-label={MOODS[mood]} title={MOODS[mood]}>
      {mood === 'ok' ? <CheckIcon /> : mood === 'unknown' ? <span aria-hidden="true">–</span> : <span aria-hidden="true">!</span>}
    </span>
  )
}

function Evidence({ docId, report, selected, onSelect }: { docId: string; report: Authenticity; selected: number | null; onSelect: (n: number) => void }) {
  return (
    <>
      {report.findings.length === 0 && (
        <>
          <p>Nothing suspicious was found. This is what the result is based on:</p>
          <ul className="plain-list">{report.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        </>
      )}
      <ol className="finding-list">
        {report.findings.map((f: Finding, i) => (
          <li key={i} className={`finding finding-${f.strength}${selected === i + 1 ? ' selected' : ''}`}>
            <span className="finding-number" aria-hidden="true">{i + 1}</span>
            <div>
              <p className="finding-title">
                {f.bbox ? <button type="button" className="finding-button" aria-pressed={selected === i + 1} onClick={() => onSelect(i + 1)}>{f.title}</button> : f.title}
              </p>
              <FindingChange finding={f} />
              <p>{f.detail}</p>
            </div>
          </li>
        ))}
      </ol>
      {report.pictures.length > 0 && (
        <div className="evidence-pictures">
          {report.pictures.map((p) => (
            <figure key={p.name}>
              <img src={evidenceUrl(docId, p.name)} alt={p.title} loading="lazy" />
              <figcaption><strong>{p.title}</strong><span>{p.note}</span></figcaption>
            </figure>
          ))}
        </div>
      )}
    </>
  )
}

function Details({ doc }: { doc: DocumentResult }) {
  return (
    <section className="card" aria-labelledby="details-title">
      <h2 id="details-title">Invoice details</h2>
      <p className="card-sub">Read automatically. Compare them with the invoice.</p>
      <dl className="invoice-details">
        {detailsOf(doc.fields).map((d) => (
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
