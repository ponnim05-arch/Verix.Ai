import { useEffect, useRef, useState } from 'react'
import { deleteDocument, imageUrl } from '../api'
import { AuthenticityPanel } from '../components/AuthenticityPanel'
import { ConfirmAction } from '../components/ConfirmAction'
import { DownloadLink } from '../components/DownloadLink'
import { EvidencePanel } from '../components/EvidencePanel'
import { FieldTable } from '../components/FieldTable'
import { Link } from '../components/Link'
import { LiveSteps } from '../components/LiveSteps'
import { ItemList } from '../components/ItemList'
import { SourceOverlay } from '../components/SourceOverlay'
import { SummaryStrip } from '../components/SummaryStrip'
import { TrustRibbon } from '../components/TrustRibbon'
import { ValidationChecks } from '../components/ValidationDetails'
import { countFields, fieldLabel, formatWhen, plural, ribbonText } from '../lib/fields'
import { isWorking, useJob } from '../lib/useJob'
import { navigate } from '../router'
import { useToast } from '../toast-context'
import type { DocumentResult } from '../types'
import { useWorkspace } from '../workspace-context'

// Everything VERIX did with one invoice: all checks, all fields with their evidence and recovery, exports.
export function DetailsPage({ docId }: { docId: string }) {
  const { doc, error } = useJob(docId)
  const { refresh } = useWorkspace()
  const wasWorking = useRef(false)

  // the library's counts change when the agent finishes: fetch them once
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
      <>
        <p role="alert" className="form-error">{error}</p>
        <p><Link to={{ name: 'history' }} className="text-link">Go to History</Link></p>
      </>
    )
  }
  if (!doc) return <p className="muted-text">Loading the document.</p>
  if (working || doc.processing === 'failed') return <ProcessingView doc={doc} error={error} />
  return <DocumentView key={doc.id} doc={doc} />
}

// A document the agent has not finished (or could not finish): its live steps, nothing else to read yet.
function ProcessingView({ doc, error }: { doc: DocumentResult; error: string | null }) {
  const { refresh } = useWorkspace()
  const toast = useToast()
  const remove = async () => {
    await deleteDocument(doc.id)
    await refresh()
    toast('Document deleted.')
    navigate({ name: 'history' })
  }
  return (
    <>
      <header className="doc-head">
        <div className="doc-title">
          <p className="crumb"><Link to={{ name: 'doc', id: doc.id }} className="text-link">Back to the result</Link></p>
          <h1 className="doc-name">{doc.filename}</h1>
        </div>
        {doc.processing === 'failed' && (
          <div className="doc-actions">
            <ConfirmAction label="Delete" question="Delete this document and its page image?" confirmLabel="Delete document" onConfirm={remove} />
          </div>
        )}
      </header>
      <section className="panel" aria-label="Processing">
        <LiveSteps doc={doc} />
        {error && <p role="alert" className="form-error">{error}</p>}
      </section>
    </>
  )
}

function DocumentView({ doc }: { doc: DocumentResult }) {
  const { summaries, refresh } = useWorkspace()
  const toast = useToast()
  const [selected, setSelected] = useState<string | null>(null)
  const evidence = useRef<HTMLDivElement>(null)
  const remove = async () => {
    await deleteDocument(doc.id)
    await refresh()
    toast('Document deleted.')
    navigate({ name: 'history' })
  }

  // one selection drives the field list, the evidence panel and the highlight on the page
  const select = (field: string) => {
    setSelected(field)
    // on a narrow screen the evidence sits above the list: bring it into view
    if (window.matchMedia?.('(max-width: 899px)').matches) {
      const quiet = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      evidence.current?.scrollIntoView?.({ block: 'start', behavior: quiet ? 'auto' : 'smooth' })
    }
  }

  const counts = countFields(doc.fields)
  const regions = doc.fields.flatMap((f) => (f.source ? [{ field: f.field, label: fieldLabel(f.field), bbox: f.source.bbox }] : []))
  const validations = doc.validations ?? []
  const focus = doc.fields.find((f) => f.field === selected) ?? doc.fields.find((f) => f.status === 'not_recoverable') ?? doc.fields[0]
  const created = summaries.find((s) => s.id === doc.id)?.created_at ?? doc.events?.[0]?.at
  const passed = doc.rule_results.filter((r) => r.passed).length
  const warnings = doc.warnings ?? []
  const fromSheet = doc.fields.length > 0 && doc.fields.every((f) => f.method === 'spreadsheet')

  return (
    <>
      <header className="doc-head">
        <div className="doc-title">
          <p className="crumb"><Link to={{ name: 'doc', id: doc.id }} className="text-link">Back to the result</Link></p>
          <h1 className="doc-name">{doc.filename}</h1>
          <p className="muted-text">Checked {formatWhen(created)}</p>
          <div className="doc-ribbon">
            <TrustRibbon size="lg" {...counts} />
            <p className="ribbon-caption">{ribbonText(counts)}</p>
          </div>
        </div>
        <div className="doc-actions">
          <DownloadLink format="pdf" id={doc.id}>Export PDF</DownloadLink>
          <DownloadLink format="json" id={doc.id}>Export JSON</DownloadLink>
          <DownloadLink format="csv" id={doc.id}>Export CSV</DownloadLink>
          <ConfirmAction label="Delete" question="Delete this document and its page image?" confirmLabel="Delete document" onConfirm={remove} />
        </div>
      </header>

      {!fromSheet && <AuthenticityPanel docId={doc.id} />}

      <SummaryStrip doc={doc} />

      <div className="split">
        <div className="doc-side">
          <section className="panel page-panel" aria-label="Page image">
            {fromSheet ? <p className="muted-text">This invoice came from a spreadsheet, so there is no page image.</p> : <SourceOverlay
              imageUrl={imageUrl(doc.id)}
              bbox={focus?.source?.bbox}
              label={focus ? fieldLabel(focus.field) : undefined}
              regions={regions}
              selected={focus?.field}
              onSelect={select}
            />}
          </section>
          <div ref={evidence} className="evidence-wrap">
            <EvidencePanel field={focus} imageUrl={imageUrl(doc.id)} docName={doc.filename} events={doc.recovery_events ?? []} />
          </div>
        </div>
        <section className="panel fields-panel" aria-labelledby="fields-title">
          <h2 id="fields-title">Completed data</h2>
          <FieldTable
            fields={doc.fields}
            rules={doc.rule_results}
            validations={validations}
            events={doc.recovery_events ?? []}
            selected={focus?.field}
            onSelect={select}
          />
        </section>
      </div>

      <ItemList doc={doc} />

      {warnings.map((w) => <p key={w} className="warning">{w}</p>)}
      {validations.length > 0 ? (
        <ValidationChecks validations={validations} fields={doc.fields} />
      ) : (
        <details className="checks panel">
          <summary>
            Checks <span className="muted-text">{plural(passed, 'rule')} passed of {doc.rule_results.length}</span>
          </summary>
          <ul className="rule-list">
            {doc.rule_results.map((r) => (
              <li key={r.name} className={r.passed ? 'rule-ok' : 'rule-bad'}>
                <span className="rule-mark">{r.passed ? 'Passed' : 'Did not pass'}</span> {r.name}: {r.detail}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}
