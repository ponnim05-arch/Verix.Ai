import { fieldConfidence } from '../lib/confidence'
import { fieldLabel, methodLabel } from '../lib/fields'
import type { FieldRecord, RecoveryEvent } from '../types'
import { ConfidenceChip, ConfidenceSignals } from './ConfidenceChip'
import { RecoveryTimeline } from './RecoveryTimeline'
import { RecoveryTrail } from './RecoveryTrail'
import { SourceCrop } from './SourceCrop'
import { SourceLinks } from './SourceLinks'
import { StatusChip } from './StatusChip'

interface Props {
  field?: FieldRecord
  imageUrl: string
  docName: string
  events?: RecoveryEvent[]
}

const Reading = ({ value, empty }: { value: string | null; empty: string }) =>
  value !== null ? <code className="mono">{value}</code> : <span className="value-missing">{empty}</span>

// What one value rests on. Read from the page: the crop of the region. Healed: the crop and the reading before and after.
// Derived: the formula and its inputs. From history: the earlier documents. Not recoverable: the reason. Every attempt is
// listed below, the failed ones with why they failed. Nothing here can be edited.
export function EvidencePanel({ field, imageUrl, docName, events = [] }: Props) {
  if (!field) {
    return (
      <section className="panel evidence" aria-label="Evidence">
        <h2>Evidence</h2>
        <p className="muted-text">Select a field to see where it was read.</p>
      </section>
    )
  }
  const label = fieldLabel(field.field)
  const { source, evidence } = field
  const confidence = fieldConfidence(field)
  const own = events.filter((e) => e.field === field.field)
  const filled = field.status === 'derived' || field.status === 'from_history'
  const sources = evidence?.source_documents ?? []
  const inputs = Object.entries(evidence?.inputs ?? {})

  return (
    <section className="panel evidence" aria-labelledby="evidence-title" data-evidence-field={field.field}>
      <div className="evidence-head">
        <h2 id="evidence-title">Evidence for {label}</h2>
        <StatusChip field={field} plain />
      </div>
      <p className="visually-hidden" role="status">Showing evidence for {label}</p>

      {field.status === 'derived' && (
        <div className="evidence-calc">
          <p className="evidence-note">Calculated as {evidence?.formula ?? 'a formula over verified values'}</p>
          {inputs.length > 0 && (
            <ul className="evidence-inputs" aria-label="Inputs">
              {inputs.map(([name, value]) => (
                <li key={name}><span className="muted-text">{fieldLabel(name)}</span> <strong className="mono">{value}</strong></li>
              ))}
            </ul>
          )}
          <p className="muted-text evidence-note">Worked out from values the agent had already confirmed. It was not read from the page.</p>
        </div>
      )}

      {field.status === 'from_history' && (
        <div className="evidence-calc">
          <p className="evidence-note">
            Filled from {sources.length === 1 ? 'an earlier document' : 'earlier documents'}
            {sources.length > 0 && <>: <SourceLinks ids={sources} /></>}
          </p>
          {evidence?.note && <p className="muted-text evidence-note">{evidence.note}</p>}
          <p className="muted-text evidence-note">Only values that were read and verified in your earlier documents are used, and never an amount, date or invoice number.</p>
        </div>
      )}

      {!filled && (
        <div className="evidence-body">
          <div className="evidence-source">
            {source ? (
              <>
                <SourceCrop imageUrl={imageUrl} bbox={source.bbox} description={`Source region for ${label} in ${docName}`} />
                <p className="evidence-page"><strong>Page {source.page}</strong></p>
              </>
            ) : (
              <p className="evidence-none">No source region was found for this field</p>
            )}
            <p className="muted-text evidence-note">Only page 1 of a document is read</p>
          </div>
          <dl className="evidence-values">
            {field.status === 'healed' ? (
              <div role="group" aria-label="Before and after" className="evidence-ba">
                <dt>Before</dt>
                <dd><Reading value={field.original_value} empty="Not read" /></dd>
                <dt>After</dt>
                <dd><strong className="mono">{field.final_value}</strong></dd>
                {field.method && (<><dt>Method</dt><dd>{methodLabel(field.method)}</dd></>)}
              </div>
            ) : (
              <>
                <dt>Original reading</dt>
                <dd><Reading value={field.original_value} empty="Not read" /></dd>
                {field.final_value !== null && (<><dt>Final value</dt><dd><strong className="mono">{field.final_value}</strong></dd></>)}
              </>
            )}
            <dt>Confidence</dt>
            <dd><ConfidenceChip field={field} /></dd>
          </dl>
        </div>
      )}

      {filled && (
        <dl className="evidence-values">
          <dt>Value</dt>
          <dd><strong className="mono">{field.final_value}</strong></dd>
          {field.method && (<><dt>Method</dt><dd>{methodLabel(field.method)}</dd></>)}
        </dl>
      )}

      {field.reason && <p className="evidence-reason"><strong>Why: </strong>{field.reason}</p>}
      {!filled && confidence && <ConfidenceSignals confidence={confidence} />}

      {(own.length > 0 || (field.recovery_history ?? []).length > 0) && (
        <div className="evidence-attempts">
          <h3>What the agent tried</h3>
          {own.length > 0 ? <RecoveryTimeline events={own} /> : <RecoveryTrail field={field} />}
        </div>
      )}
    </section>
  )
}
