import { useId, useState } from 'react'
import type { ReviewInput } from '../apitypes'
import { fieldLabel, isReviewed } from '../lib/fields'
import type { FieldRecord, RuleResult } from '../types'
import { RecoveryTrail } from './RecoveryTrail'
import { ReviewedNote, ReviewForm } from './ReviewForm'
import { StatusChip } from './StatusChip'

interface Props {
  fields: FieldRecord[]
  rules?: RuleResult[]
  selected?: string | null
  onSelect?: (field: string) => void
  onReview?: (field: string, input: ReviewInput) => Promise<void>
  onRemoveReview?: (field: string) => Promise<void>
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

function Row({ field, rules, selected, onSelect, onReview, onRemoveReview }: Omit<Props, 'fields' | 'selected'> & { field: FieldRecord; selected: boolean }) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  const reviewed = isReviewed(field)
  const related = (rules ?? []).filter((r) => r.fields.includes(field.field))

  return (
    <li className={`field-row${selected ? ' selected' : ''}`} data-field={field.field} aria-current={selected ? 'true' : undefined}>
      <div className="field-main" onClick={() => onSelect?.(field.field)}>
        <button type="button" className="field-name" onClick={(e) => { e.stopPropagation(); onSelect?.(field.field) }}>
          {fieldLabel(field.field)}
        </button>
        <div className="field-value"><FieldValue field={field} /></div>
        <StatusChip status={field.status} reviewed={reviewed} />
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
      {field.status === 'needs_review' && (reviewed ? (
        <ReviewedNote field={field} onRemove={onRemoveReview ? () => onRemoveReview(field.field) : undefined} />
      ) : onReview ? (
        <ReviewForm field={field} onSave={(input) => onReview(field.field, input)} />
      ) : null)}
      {open && (
        <div className="why" id={panel}>
          {field.verification && <p className="why-note">Verification: {field.verification}</p>}
          <RecoveryTrail field={field} />
          {(field.recovery_history ?? []).length === 0 && <p className="muted-text">No recovery attempts were needed or possible.</p>}
          {related.length > 0 && (
            <ul className="rule-list">
              {related.map((r) => (
                <li key={r.name} className={r.passed ? 'rule-ok' : 'rule-bad'}>
                  <span className="rule-mark">{r.passed ? 'Passed' : 'Did not pass'}</span> {r.name}: {r.detail}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </li>
  )
}

export function FieldTable({ fields, selected, ...rest }: Props) {
  return (
    <ul className="field-list">
      {fields.map((f) => (
        <Row key={f.field} field={f} selected={selected === f.field} {...rest} />
      ))}
    </ul>
  )
}
