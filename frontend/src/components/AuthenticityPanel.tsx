import { useEffect, useState } from 'react'
import { ApiError, authenticityReportUrl, evidenceUrl, getAuthenticity, imageUrl } from '../api'
import type { Authenticity, Finding } from '../apitypes'
import { CHECKS, marksOf, sortChecks, STRENGTHS, VERDICTS } from '../lib/authenticity'
import { fieldLabel, plural } from '../lib/fields'
import { DownloadLink } from './DownloadLink'
import { RegionViewer } from './RegionViewer'

type State = { status: 'loading' } | { status: 'missing' | 'failed'; message: string } | { status: 'ready'; report: Authenticity }

export function AuthenticityPanel({ docId }: { docId: string }) {
  const [state, setState] = useState<State>({ status: 'loading' })
  useEffect(() => {
    let live = true
    getAuthenticity(docId)
      .then((report) => live && setState({ status: 'ready', report }))
      .catch((e: Error) => live && setState({ status: e instanceof ApiError && e.status === 404 ? 'missing' : 'failed', message: e.message }))
    return () => {
      live = false
    }
  }, [docId])

  if (state.status === 'ready') return <Report docId={docId} report={state.report} />
  return (
    <section className="panel auth-panel" aria-labelledby="auth-title">
      <h2 id="auth-title">Authenticity</h2>
      {state.status === 'loading' && <p className="muted-text">Loading the authenticity check.</p>}
      {state.status === 'missing' && <p className="muted-text">{state.message}</p>}
      {state.status === 'failed' && <p role="alert" className="form-error">The authenticity check could not be loaded. {state.message}</p>}
    </section>
  )
}

function Report({ docId, report }: { docId: string; report: Authenticity }) {
  const marks = marksOf(report.findings)
  const [selected, setSelected] = useState<number | null>(marks[0]?.number ?? null)
  const { label, tone } = VERDICTS[report.verdict]
  const flaggedCount = report.checks.filter((c) => c.status === 'flagged').length
  const ran = report.checks.filter((c) => c.status === 'passed' || c.status === 'flagged').length

  return (
    <section className={`panel auth-panel auth-${tone}`} aria-labelledby="auth-title">
      <div className="auth-head">
        <div>
          <h2 id="auth-title" className="auth-kicker">Authenticity</h2>
          <p className="auth-verdict">{label}</p>
          <p className="auth-headline">{report.headline}</p>
        </div>
        <div className="auth-side">
          <DownloadLink format="pdf" url={authenticityReportUrl(docId)}>Download report</DownloadLink>
          <p className="auth-points">
            <strong>{report.risk_points}</strong> of 100 risk points
            <span className="muted-text">Added up by fixed rules. Not a probability.</span>
          </p>
        </div>
      </div>

      {report.reasons.length > 0 && (
        <ul className="auth-reasons">{report.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
      )}

      {report.findings.length > 0 && (
        <div className={marks.length > 0 ? 'auth-evidence' : undefined}>
          {marks.length > 0 && <RegionViewer imageUrl={imageUrl(docId)} marks={marks} selected={selected} onSelect={setSelected} />}
          <div>
            <h3>What was found</h3>
            <ol className="finding-list">
              {report.findings.map((f, i) => (
                <FindingItem key={i} finding={f} number={i + 1} selected={selected === i + 1} onSelect={f.bbox ? () => setSelected(i + 1) : undefined} />
              ))}
            </ol>
          </div>
        </div>
      )}

      {report.pictures.length > 0 && (
        <details className="checks">
          <summary>Evidence pictures <span className="muted-text">{plural(report.pictures.length, 'picture')}</span></summary>
          <div className="evidence-pictures">
            {report.pictures.map((p) => (
              <figure key={p.name}>
                <img src={evidenceUrl(docId, p.name)} alt={p.title} loading="lazy" />
                <figcaption><strong>{p.title}</strong><span>{p.note}</span></figcaption>
              </figure>
            ))}
          </div>
        </details>
      )}

      <details className="checks" open={flaggedCount === 0}>
        <summary>All checks <span className="muted-text">{ran} of {report.checks.length} could be carried out, {flaggedCount} flagged</span></summary>
        <ul className="auth-checks">
          {sortChecks(report.checks).map((c) => (
            <li key={c.id}>
              <span className={`auth-check auth-check-${c.status}`}>{CHECKS[c.status]}</span>
              <span className="auth-check-name">{c.label}</span>
              <span className="muted-text">{c.summary}</span>
            </li>
          ))}
        </ul>
      </details>

      <details className="checks">
        <summary>GSTIN, QR code and file details</summary>
        <dl className="auth-facts">
          <Fact name="GSTIN" value={report.gstin.number ? `${report.gstin.number}${report.gstin.state ? `, ${report.gstin.state}` : ''}` : 'Not read'} />
          <Fact name="Official register" value={report.gstin.registry_note} />
          <Fact name="QR code" value={report.qr.note} />
          {Object.entries(report.qr.fields).map(([k, v]) => <Fact key={`qr-${k}`} name={`QR: ${k}`} value={v} mono />)}
          {Object.entries(report.file.facts).map(([k, v]) => <Fact key={`file-${k}`} name={k} value={v} />)}
          <Fact name="Fingerprint (SHA-256)" value={report.file.sha256} mono />
        </dl>
      </details>

      <details className="checks">
        <summary>What this check cannot do</summary>
        <ul className="auth-limits">{report.limits.map((l) => <li key={l}>{l}</li>)}</ul>
      </details>
    </section>
  )
}

// Only the file's own past shows what stood there before; every other check compares the page with something else on it.
const isTrace = (f: Finding) => ['pdf_history', 'pdf_overlay', 'pdf_annotations'].includes(f.check)

function Fact({ name, value, mono = false }: { name: string; value: string; mono?: boolean }) {
  return <><dt>{name}</dt><dd className={mono ? 'mono' : undefined}>{value}</dd></>
}

function FindingItem({ finding, number, selected, onSelect }: { finding: Finding; number: number; selected: boolean; onSelect?: () => void }) {
  return (
    <li className={`finding finding-${finding.strength}${selected ? ' selected' : ''}`}>
      <span className="finding-number" aria-hidden="true">{number}</span>
      <div>
        <p className="finding-title">
          {onSelect ? <button type="button" className="finding-button" aria-pressed={selected} onClick={onSelect}>{finding.title}</button> : finding.title}
        </p>
        <p className="finding-strength">{STRENGTHS[finding.strength]}{finding.field ? `, ${fieldLabel(finding.field)}` : ''}</p>
        {finding.before && finding.after && (
          isTrace(finding)
            ? <p className="finding-change"><span className="visually-hidden">Before: </span><del>{finding.before}</del> <span aria-hidden="true">→</span> <span className="visually-hidden">now: </span><ins>{finding.after}</ins></p>
            : <p className="finding-change">expected {finding.before}, page says <strong>{finding.after}</strong></p>
        )}
        <p>{finding.detail}</p>
      </div>
    </li>
  )
}
