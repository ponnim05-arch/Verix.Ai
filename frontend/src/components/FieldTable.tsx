import { useId, useState } from 'react'
import { fieldConfidence, isLowConfidence } from '../lib/confidence'
import { fieldLabel, plural, sortValidations, STATUS_LABELS } from '../lib/fields'
import type { StatusName } from '../lib/fields'
import type { FieldRecord, RecoveryEvent, RuleResult, Validation } from '../types'
import { ConfidenceChip, ConfidenceSignals } from './ConfidenceChip'
import { RecoveryTimeline } from './RecoveryTimeline'
import { RecoveryTrail } from './RecoveryTrail'
import { StatusChip } from './StatusChip'
import { ValidationDetails } from './ValidationDetails'

interface Props {
  fields: FieldRecord[]
  rules?: RuleResult[]
  validations?: Validation[]
  events?: RecoveryEvent[]
  selected?: string | null
  onSelect?: (field: string) => void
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

type RowProps = Omit<Props, 'fields' | 'selected' | 'events'> & { field: FieldRecord; allFields: FieldRecord[]; events: RecoveryEvent[]; selected: boolean }

function Row({ field, allFields, rules, validations, events, selected, onSelect }: RowProps) {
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
      {open && (
        <div className="why" id={panel}>
          {(field.checks_passed ?? []).length > 0 && <p className="why-note">Verification: {(field.checks_passed ?? []).join('; ')}</p>}
          {field.reason && <p className="why-note">{field.reason}</p>}
          {field.evidence?.note && <p className="why-note">{field.evidence.note}</p>}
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

const STATUS_ORDER: StatusName[] = ['verified', 'healed', 'derived', 'from_history', 'not_recoverable']

export function FieldTable({ fields, selected, events = [], ...rest }: Props) {
  const [lowOnly, setLowOnly] = useState(false)
  const [state, setState] = useState<StatusName | 'all'>('all')
  const present = STATUS_ORDER.filter((s) => fields.some((f) => f.status === s))
  const shown = fields.filter((f) => (!lowOnly || isLowConfidence(f)) && (state === 'all' || f.status === state))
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
            <select id="field-state-filter" className="input" value={state} onChange={(e) => setState(e.target.value as StatusName | 'all')}>
              <option value="all">All statuses</option>
              {present.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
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
            <Row key={f.field} field={f} allFields={fields} events={events} selected={selected === f.field} {...rest} />
          ))}
        </ul>
      )}
    </>
  )
}
