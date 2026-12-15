import { useEffect, useRef, useState } from 'react'
import { deleteDocument, getDocument, imageUrl, removeReview, reviewField } from '../api'
import type { ReviewInput } from '../apitypes'
import { ConfirmAction } from '../components/ConfirmAction'
import { DownloadLink } from '../components/DownloadLink'
import { EvidencePanel } from '../components/EvidencePanel'
import { FieldTable } from '../components/FieldTable'
import { RecoveryPanel } from '../components/RecoveryPanel'
import { Link } from '../components/Link'
import { SourceOverlay } from '../components/SourceOverlay'
import { SummaryStrip } from '../components/SummaryStrip'
import { TrustRibbon } from '../components/TrustRibbon'
import { ValidationChecks } from '../components/ValidationDetails'
import { countFields, fieldLabel, formatWhen, plural, ribbonText } from '../lib/fields'
import { useRecovery } from '../lib/useRecovery'
import { navigate } from '../router'
import { useToast } from '../toast-context'
import type { DocumentResult } from '../types'
import { useWorkspace } from '../workspace-context'

export function ResultsPage({ docId }: { docId: string }) {
  const [doc, setDoc] = useState<DocumentResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    getDocument(docId).then((d) => live && setDoc(d)).catch((e: Error) => live && setError(e.message))
    return () => {
      live = false
    }
  }, [docId])

  if (error) {
    return (
      <>
        <p role="alert" className="form-error">{error}</p>
        <p><Link to={{ name: 'library' }} className="text-link">Back to the library</Link></p>
      </>
    )
  }
  if (!doc) return <p className="muted-text">Loading the document.</p>
  return <DocumentView key={doc.id} doc={doc} onDoc={setDoc} />
}

function DocumentView({ doc, onDoc }: { doc: DocumentResult; onDoc: (doc: DocumentResult) => void }) {
  const { summaries, applyDocument, refresh } = useWorkspace()
  const toast = useToast()
  const [selected, setSelected] = useState<string | null>(null)
  const evidence = useRef<HTMLDivElement>(null)
  const changed = (next: DocumentResult) => {
    onDoc(next)
    applyDocument(next)
  }
  const recovery = useRecovery({
    doc,
    onResult: (next) => {
      changed(next)
      void refresh() // the library and the totals follow the server
    },
    onSettled: (note) => { if (note.kind !== 'error') toast(note.message) },
  })
  const review = async (field: string, input: ReviewInput) => {
    changed(await reviewField(doc.id, field, input))
    toast(
      input.decision === 'rejected'
        ? `You rejected the reading for ${fieldLabel(field)}. It still needs a value from you.`
        : `Review saved for ${fieldLabel(field)}. It stays marked as not machine-verified.`,
    )
  }
  const unreview = async (field: string) => {
    changed(await removeReview(doc.id, field))
    toast(`Review removed from ${fieldLabel(field)}.`)
  }
  const remove = async () => {
    await deleteDocument(doc.id)
    await refresh()
    toast('Document deleted.')
    navigate({ name: 'library' })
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
  const focus = doc.fields.find((f) => f.field === selected) ?? doc.fields.find((f) => f.status === 'needs_review') ?? doc.fields[0]
  const created = summaries.find((s) => s.id === doc.id)?.created_at ?? doc.events?.[0]?.at
  const passed = doc.rule_results.filter((r) => r.passed).length
  const warnings = doc.warnings ?? []

  return (
    <>
      <header className="doc-head">
        <div className="doc-title">
          <p className="crumb"><Link to={{ name: 'library' }} className="text-link">Library</Link></p>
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

      <SummaryStrip doc={doc} />
      <RecoveryPanel doc={doc} control={recovery} />

      <div className="split">
        <div className="doc-side">
          <div ref={evidence} className="evidence-wrap">
            <EvidencePanel field={focus} imageUrl={imageUrl(doc.id)} docName={doc.filename} />
          </div>
          <section className="panel page-panel" aria-label="Page image">
            <SourceOverlay
              imageUrl={imageUrl(doc.id)}
              bbox={focus?.source?.bbox}
              label={focus ? fieldLabel(focus.field) : undefined}
              regions={regions}
              selected={focus?.field}
              onSelect={select}
            />
          </section>
        </div>
        <section className="panel fields-panel" aria-labelledby="fields-title">
          <h2 id="fields-title">Fields</h2>
          <FieldTable
            fields={doc.fields}
            rules={doc.rule_results}
            validations={validations}
            events={doc.recovery_events ?? []}
            reviewEvents={doc.events ?? []}
            selected={focus?.field}
            onSelect={select}
            onReview={review}
            onRemoveReview={unreview}
            retry={{
              run: (field) => void recovery.run([field]),
              running: recovery.running,
              target: recovery.target,
              note: recovery.note && recovery.note.docId === doc.id && recovery.note.target ? { field: recovery.note.target, kind: recovery.note.kind, message: recovery.note.message } : null,
            }}
          />
        </section>
      </div>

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
