import { useId, useState } from 'react'
import type { ReviewInput } from '../apitypes'
import { fieldConfidence, isLowConfidence } from '../lib/confidence'
import { fieldLabel, fieldState, isReviewed, plural, sortValidations, STATE_LABELS } from '../lib/fields'
import { canRetryField } from '../lib/recovery'
import type { StateName } from '../lib/fields'
import type { Event, FieldRecord, RecoveryEvent, RuleResult, Validation2 } from '../types'
import { ConfidenceChip, ConfidenceSignals } from './ConfidenceChip'
import { RecoveryTimeline, SuggestionNote } from './RecoveryTimeline'
import { Spinner } from './RecoveryPanel'
import { RecoveryTrail } from './RecoveryTrail'
import { ReviewedNote, ReviewForm, ReviewHistory } from './ReviewForm'
import { StatusChip } from './StatusChip'
import { ValidationDetails } from './ValidationDetails'

interface Props {
  fields: FieldRecord[]
  rules?: RuleResult[]
  validations?: Validation2[]
  events?: RecoveryEvent[]
  reviewEvents?: Event[] // the document's audit timeline; only the review entries of a field are shown
  selected?: string | null
  onSelect?: (field: string) => void
  onReview?: (field: string, input: ReviewInput) => Promise<void>
  onRemoveReview?: (field: string) => Promise<void>
  retry?: RetryControl
}

// What the Why panel needs to retry one field: the shared recovery state of the page.
export interface RetryControl {
  run: (field: string) => void
  running: boolean
  target: string | null
  note: { field: string; kind: string; message: string } | null
}

export function FieldValue({ field }: { field: FieldRecord }) {
  const { final_value: final, original_value: original } = field
  if (final !== null) {
    return (
      <>
        <strong className="mono field-value-main">{final}</strong>
        {original !== null && original !== final && (
          <span className="value-sub">Read as <code className="mono">{original}</code></span>
        )}
      </>
    )
  }
  return (
    <>
      <span className="value-missing">Not verified</span>
      <span className="value-sub">
        {original !== null ? <>Read as <code className="mono">{original}</code></> : 'Not read'}
      </span>
    </>
  )
}

type RowProps = Omit<Props, 'fields' | 'selected' | 'events' | 'reviewEvents'> & { field: FieldRecord; allFields: FieldRecord[]; events: RecoveryEvent[]; reviewHistory: Event[]; selected: boolean }

function Row({ field, allFields, rules, validations, events, reviewHistory, selected, onSelect, onReview, onRemoveReview, retry }: RowProps) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  const related = (rules ?? []).filter((r) => r.fields.includes(field.field))
  const checks = (validations ?? []).filter((v) => v.fields.includes(field.field))
  const history = events.filter((e) => e.field === field.field)
  const confidence = fieldConfidence(field)

  return (
    <li className={`field-row${selected ? ' selected' : ''}`} data-field={field.field} aria-current={selected ? 'true' : undefined}>
      <div className="field-main" onClick={() => onSelect?.(field.field)}>
        <button type="button" className="field-name" aria-pressed={selected} onClick={(e) => { e.stopPropagation(); onSelect?.(field.field) }}>
          {fieldLabel(field.field)}
        </button>
        <div className="field-value">
          <FieldValue field={field} />
          {field.suggestion && (
            <span className="value-sub suggestion-inline">
              Machine suggestion (not verified): <code className="mono">{field.suggestion.value}</code>
            </span>
          )}
        </div>
        <div className="field-chips">
          <StatusChip field={field} />
          <ConfidenceChip field={field} />
        </div>
        <button
          type="button"
          className="btn btn-quiet why-toggle"
          aria-expanded={open}
          aria-controls={panel}
          onClick={(e) => { e.stopPropagation(); setOpen(!open) }}
        >
          Why
        </button>
      </div>
      {field.status === 'needs_review' && (isReviewed(field) ? (
        <ReviewedNote field={field} onRemove={onRemoveReview ? () => onRemoveReview(field.field) : undefined} />
      ) : onReview ? (
        <ReviewForm field={field} onSave={(input) => onReview(field.field, input)} />
      ) : null)}
      <ReviewHistory events={reviewHistory} />
      {open && (
        <div className="why" id={panel}>
          {field.verification && <p className="why-note">Verification: {field.verification}</p>}
          {field.suggestion && <SuggestionNote suggestion={field.suggestion} />}
          {confidence && <ConfidenceSignals confidence={confidence} />}
          {checks.length > 0 ? (
            <div className="why-checks">
              <h4>Checks that cover this field</h4>
              {sortValidations(checks).map((v) => <ValidationDetails key={v.rule} validation={v} fields={allFields} forField={field.field} />)}
            </div>
          ) : related.length > 0 && (
            <ul className="rule-list">
              {related.map((r) => (
                <li key={r.name} className={r.passed ? 'rule-ok' : 'rule-bad'}>
                  <span className="rule-mark">{r.passed ? 'Passed' : 'Did not pass'}</span> {r.name}: {r.detail}
                </li>
              ))}
            </ul>
          )}
          {retry && canRetryField(field) && (
            <div className="why-retry">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={retry.running}
                aria-busy={retry.running && retry.target === field.field ? true : undefined}
                onClick={() => retry.run(field.field)}
              >
                {retry.running && retry.target === field.field ? (<><Spinner />Recovering…</>) : 'Retry recovery for this field'}
              </button>
              {retry.note?.field === field.field && <p className={`recovery-result recovery-${retry.note.kind}`}>{retry.note.message}</p>}
            </div>
          )}
          {history.length > 0 ? (
            <div className="why-recovery">
              <h4>Recovery</h4>
              <RecoveryTimeline events={history} />
            </div>
          ) : (
            <>
              <RecoveryTrail field={field} />
              {(field.recovery_history ?? []).length === 0 && <p className="muted-text">No recovery attempts were needed or possible.</p>}
            </>
          )}
        </div>
      )}
    </li>
  )
}

const STATE_ORDER: StateName[] = ['verified', 'recovered', 'pending_verification', 'needs_review', 'human_reviewed', 'rejected', 'not_processed']

export function FieldTable({ fields, selected, events = [], reviewEvents = [], ...rest }: Props) {
  const [lowOnly, setLowOnly] = useState(false)
  const [state, setState] = useState<StateName | 'all'>('all')
  const present = STATE_ORDER.filter((s) => fields.some((f) => fieldState(f) === s))
  const shown = fields.filter((f) => (!lowOnly || isLowConfidence(f)) && (state === 'all' || fieldState(f) === state))
  const filtered = lowOnly || state !== 'all'
  return (
    <>
      <div className="field-filters" role="group" aria-label="Filter fields">
        <button type="button" className="chip-btn" aria-pressed={lowOnly} onClick={() => setLowOnly(!lowOnly)}>
          Low confidence only
        </button>
        {present.length > 1 && (
          <div className="field-inline field-inline-row">
            <label htmlFor="field-state-filter">Status</label>
            <select id="field-state-filter" className="input" value={state} onChange={(e) => setState(e.target.value as StateName | 'all')}>
              <option value="all">All statuses</option>
              {present.map((s) => <option key={s} value={s}>{STATE_LABELS[s]}</option>)}
            </select>
          </div>
        )}
        {filtered && <p className="muted-text" role="status">Showing {shown.length} of {plural(fields.length, 'field')}</p>}
      </div>
      {shown.length === 0 ? (
        <p className="muted-text field-empty">No fields match this filter.</p>
      ) : (
        <ul className="field-list">
          {shown.map((f) => (
            <Row key={f.field} field={f} allFields={fields} events={events} reviewHistory={reviewEvents.filter((e) => e.kind === 'review' && e.field === f.field)} selected={selected === f.field} {...rest} />
          ))}
        </ul>
      )}
    </>
  )
}
