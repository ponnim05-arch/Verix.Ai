import { fieldLabel, formatWhen, VALIDATION_LINE } from '../lib/fields'
import { fieldConfidence } from '../lib/confidence'
import type { FieldRecord } from '../types'
import { ConfidenceChip, ConfidenceSignals } from './ConfidenceChip'
import { SuggestionNote } from './RecoveryTimeline'
import { SourceCrop } from './SourceCrop'
import { StatusChip } from './StatusChip'

interface Props {
  field?: FieldRecord
  imageUrl: string
  docName: string
}

// Where one field was read and what was read there: the crop of the page, the original reading and the final value
// side by side. Nothing is drawn for a field with no recorded region; another field's region is never shown instead.
export function EvidencePanel({ field, imageUrl, docName }: Props) {
  if (!field) {
    return (
      <section className="panel evidence" aria-label="Evidence">
        <h2>Evidence</h2>
        <p className="muted-text">Select a field to see where it was read.</p>
      </section>
    )
  }
  const label = fieldLabel(field.field)
  const source = field.source
  const confidence = fieldConfidence(field)
  return (
    <section className="panel evidence" aria-labelledby="evidence-title" data-evidence-field={field.field}>
      <div className="evidence-head">
        <h2 id="evidence-title">Evidence for {label}</h2>
        <StatusChip field={field} />
      </div>
      <p className="visually-hidden" role="status">Showing evidence for {label}</p>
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
          <dt>Original reading</dt>
          <dd>{field.original_value !== null ? <code className="mono">{field.original_value}</code> : <span className="value-missing">Not read</span>}</dd>
          <dt>Final value</dt>
          <dd>{field.final_value !== null ? <strong className="mono">{field.final_value}</strong> : <span className="value-missing">Not verified</span>}</dd>
          {field.review && (
            <>
              <dt>{field.review.decision === 'rejected' ? 'Rejected reading' : 'Your value (not machine-verified)'}</dt>
              <dd>
                <strong className="mono">{field.review.value}</strong>
                <span className="value-sub">
                  {field.review.decision === 'rejected' ? 'Rejected by you.' : 'You decided this.'} {formatWhen(field.review.at)}
                </span>
                {field.review.decision !== 'rejected' && field.review.validation && (
                  <span className="value-sub">{VALIDATION_LINE[field.review.validation]}</span>
                )}
              </dd>
            </>
          )}
          <dt>Confidence</dt>
          <dd><ConfidenceChip field={field} /></dd>
        </dl>
      </div>
      {field.suggestion && <SuggestionNote suggestion={field.suggestion} />}
      {confidence && <ConfidenceSignals confidence={confidence} />}
    </section>
  )
}
