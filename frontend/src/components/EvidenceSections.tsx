import { evidenceUrl } from '../api'
import type { Authenticity, Check, CheckGroup, CheckResult, Finding } from '../apitypes'
import { CHECK_GROUPS, RESULT_ORDER, RESULTS, STRENGTHS } from '../lib/authenticity'
import { fieldLabel, formatWhen } from '../lib/fields'
import { ChevronIcon } from './Icons'
import { FindingChange } from './FindingChange'

interface Props {
  docId: string
  report: Authenticity
  selected: number | null
  onSelect: (number: number) => void // show the place of a finding on the page
}

const RELIABILITY = { high: 'High: when this check finds something, it is rarely wrong', medium: 'Medium: it can be wrong now and then', low: 'Low: a hint, not more' }

// Every check in one of ten sections: what was looked at, what came out, the evidence, and what the check cannot do.
export function EvidenceSections({ docId, report, selected, onSelect }: Props) {
  return (
    <div className="sections">
      {CHECK_GROUPS.map(({ id, title }) => {
        const checks = report.checks.filter((c) => c.group === id)
        const worst = RESULT_ORDER.find((r) => checks.some((c) => c.result === r))
        if (!worst) return null
        return (
          <details key={id} className="section">
            <summary>
              <span className="section-title">{title}</span>
              <span className="section-sum">{sumUp(checks)}</span>
              <ResultTag result={worst} />
              <ChevronIcon />
            </summary>
            <div className="section-body">
              {checks.map((c) => <CheckBlock key={c.id} check={c} report={report} selected={selected} onSelect={onSelect} />)}
              <Extras group={id} docId={docId} report={report} />
            </div>
          </details>
        )
      })}
    </div>
  )
}

function sumUp(checks: Check[]): string {
  const count = (r: CheckResult) => checks.filter((c) => c.result === r).length
  return RESULT_ORDER.filter((r) => count(r) > 0).map((r) => `${count(r)} ${RESULTS[r].toLowerCase()}`).join(', ')
}

export const ResultTag = ({ result }: { result: CheckResult }) => <span className={`result-tag result-tag-${result}`}>{RESULTS[result]}</span>

function CheckBlock({ check, report, selected, onSelect }: { check: Check; report: Authenticity } & Pick<Props, 'selected' | 'onSelect'>) {
  const found = report.findings.map((f, i) => ({ f, number: i + 1 })).filter(({ f }) => f.check === check.id)
  return (
    <article className="check-block">
      <header><h3>{check.label}</h3><ResultTag result={check.result} /></header>
      <dl>
        <dt>What was checked</dt><dd>{check.looks_at}</dd>
        <dt>What came out</dt><dd>{check.summary}</dd>
        {check.limitation && <><dt>Limits</dt><dd>{check.limitation}</dd></>}
      </dl>
      {found.length > 0 && (
        <ol className="finding-list">
          {found.map(({ f, number }) => <FindingItem key={number} finding={f} number={number} selected={selected === number} onSelect={onSelect} />)}
        </ol>
      )}
    </article>
  )
}

function FindingItem({ finding, number, selected, onSelect }: { finding: Finding; number: number; selected: boolean; onSelect: (n: number) => void }) {
  return (
    <li className={`finding finding-${finding.strength}${selected ? ' selected' : ''}`}>
      <span className="finding-number" aria-hidden="true">{number}</span>
      <div>
        <p className="finding-title">{finding.title}</p>
        <p className="finding-strength">{STRENGTHS[finding.strength]}{finding.field ? `, ${fieldLabel(finding.field).toLowerCase()}` : ''}</p>
        <FindingChange finding={finding} />
        <p>{finding.detail}</p>
        {finding.reliability && <p className="finding-more"><strong>How reliable is this check?</strong> {RELIABILITY[finding.reliability]}.</p>}
        {finding.action && <p className="finding-more"><strong>What to do:</strong> {finding.action}</p>}
        {finding.bbox && <button type="button" className="text-button" aria-pressed={selected} onClick={() => onSelect(number)}>Show it on the page</button>}
      </div>
    </li>
  )
}

function Extras({ group, docId, report }: { group: CheckGroup; docId: string; report: Authenticity }) {
  const { gstin, qr, file, timeline } = report
  const pictures = report.pictures.filter((p) => (group === 'pdf' ? p.name === 'earlier' : group === 'image' && p.name !== 'earlier'))
  return (
    <>
      {group === 'gst' && (
        <Facts title="The GST number" rows={[
          ['GSTIN', gstin.number ?? 'Not read'], ['State', gstin.state], ['GST register', gstin.registry_note], ['Legal name', gstin.legal_name], ['Trade name', gstin.trade_name],
          ['Registration', gstin.registration_status], ['Registered address', gstin.registered_address],
        ]} />
      )}
      {group === 'qr' && <Facts title="What the QR code says" rows={[['QR code', qr.note], ...Object.entries(qr.fields)]} />}
      {group === 'metadata' && <Facts title="About the file" rows={[...Object.entries(file.facts), ['Pages', String(file.pages)], ['Fingerprint (SHA-256)', file.sha256]]} />}
      {group === 'pdf' && timeline.length > 0 && (
        <div className="extra">
          <h3>History of the file</h3>
          <p className="muted-text">These dates come from the file itself. Whoever made the file could set them.</p>
          <ol className="timeline">
            {timeline.map((m, i) => <li key={i}><span className="timeline-at">{m.at ? formatWhen(m.at) : 'No date'}</span><span>{m.what}<small>{m.source}</small></span></li>)}
          </ol>
        </div>
      )}
      {pictures.length > 0 && (
        <div className="evidence-pictures">
          {pictures.map((p) => (
            <figure key={p.name}>
              <a href={evidenceUrl(docId, p.name)} target="_blank" rel="noreferrer"><img src={evidenceUrl(docId, p.name)} alt={p.title} loading="lazy" /></a>
              <figcaption><strong>{p.title}</strong><span>{p.note}</span></figcaption>
            </figure>
          ))}
        </div>
      )}
    </>
  )
}

function Facts({ title, rows }: { title: string; rows: [string, string | null][] }) {
  return (
    <div className="extra">
      <h3>{title}</h3>
      <dl className="auth-facts">{rows.flatMap(([k, v]) => (v ? [<dt key={`${k}-t`}>{k}</dt>, <dd key={`${k}-d`}>{v}</dd>] : []))}</dl>
    </div>
  )
}
