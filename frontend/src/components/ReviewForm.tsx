import { useId, useState } from 'react'
import type { FormEvent } from 'react'
import type { ReviewInput } from '../apitypes'
import { formatWhen, VALIDATION_LINE } from '../lib/fields'
import type { Event, FieldRecord } from '../types'
import { ConfirmAction } from './ConfirmAction'

interface Props {
  field: FieldRecord
  onSave: (input: ReviewInput) => Promise<void>
}

// A person's decision on a field the machine could not verify. It is recorded next to the field; the field itself stays unverified.
export function ReviewForm({ field, onSave }: Props) {
  const id = useId()
  const [value, setValue] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save(input: ReviewInput) {
    setBusy(true)
    setError(null)
    try {
      await onSave(input)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the review.')
    } finally {
      setBusy(false)
    }
  }

  const extra = note.trim() ? { note: note.trim() } : {}
  const confirm = () => save({ decision: 'confirmed', value: field.original_value as string, ...extra })
  const suggestion = field.suggestion
  const correct = (e: FormEvent) => {
    e.preventDefault()
    if (busy || !value.trim()) return
    void save({ decision: 'corrected', value: value.trim(), ...extra })
  }

  return (
    <form className="review-form" onSubmit={correct} data-review-form>
      {suggestion && (
        <div className="review-suggestion">
          <p className="review-suggestion-line">
            <span className="reviewed-label">Machine suggestion (not verified)</span>
            <code className="mono suggestion-value">{suggestion.value}</code>
          </p>
          <div className="review-confirm">
            <button
              type="button"
              className="btn btn-secondary"
              data-focus
              disabled={busy}
              onClick={() => void save({ decision: 'accepted_suggestion', value: suggestion.value, ...extra })}
            >
              Accept suggestion
            </button>
            <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => void save({ decision: 'rejected', ...extra })}>
              Reject
            </button>
          </div>
          <p className="review-hint">
            Accepting records your approval. It is not machine verification: the field stays Needs Human Review and shows as Reviewed by you.
          </p>
        </div>
      )}
      {field.original_value !== null && (
        <div className="review-confirm">
          <button type="button" className="btn btn-secondary" data-focus={suggestion ? undefined : true} disabled={busy} onClick={() => void confirm()}>
            Confirm reading
          </button>
          <span className="review-hint">if it matches the page</span>
        </div>
      )}
      <div className="review-fields">
        <div>
          <label htmlFor={`${id}-value`}>Enter the correct value</label>
          <input
            id={`${id}-value`}
            className="input mono"
            type="text"
            autoComplete="off"
            spellCheck={false}
            maxLength={200}
            value={value}
            disabled={busy}
            data-focus={field.original_value === null && !suggestion ? true : undefined}
            onChange={(e) => setValue(e.target.value)}
          />
        </div>
        <div>
          <label htmlFor={`${id}-note`}>Note (optional)</label>
          <input
            id={`${id}-note`}
            className="input"
            type="text"
            autoComplete="off"
            maxLength={500}
            value={note}
            disabled={busy}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        <button type="submit" className="btn btn-secondary" disabled={busy || !value.trim()}>
          Save value
        </button>
      </div>
      {error && <p role="alert" className="form-error">{error}</p>}
    </form>
  )
}

const DECISION_LINE = {
  confirmed: 'You confirmed what the document reads.',
  corrected: 'You entered a different value.',
  accepted_suggestion: 'You accepted the machine suggestion. That is your approval, not machine verification.',
  rejected: 'You rejected the machine reading or suggestion. No value was entered.',
} as const

// The audit trail of the person's decisions on one field, oldest first, kept after a review is removed.
export function ReviewHistory({ events }: { events: Event[] }) {
  if (events.length === 0) return null
  return (
    <section className="review-history" aria-label="Human review history">
      <h4>Human review history</h4>
      <ul>
        {events.map((e, i) => (
          <li key={`${e.at}-${i}`}>
            <time className="mono tl-time" dateTime={e.at}>{formatWhen(e.at)}</time> <span>{e.message}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function ReviewedNote({ field, onRemove }: { field: FieldRecord; onRemove?: () => Promise<void> }) {
  const review = field.review
  if (!review) return null
  const rejected = review.decision === 'rejected'
  return (
    <div className={`reviewed-note${rejected ? ' reviewed-rejected' : ''}`}>
      {rejected && <p className="reviewed-title">Rejected by you</p>}
      <div className="reviewed-line">
        <span className="reviewed-label">{rejected ? 'Rejected reading' : 'Your value (not machine-verified)'}</span>
        <span className="mono reviewed-value">{review.value}</span>
      </div>
      {!rejected && review.previous_value != null && review.previous_value !== review.value && (
        <div className="reviewed-line">
          <span className="reviewed-label">Machine reading was</span>
          <code className="mono">{review.previous_value}</code>
        </div>
      )}
      {!rejected && review.validation && <p className={`reviewed-check reviewed-check-${review.validation}`}>{VALIDATION_LINE[review.validation]}</p>}
      <p className="reviewed-meta">
        {DECISION_LINE[review.decision]} {formatWhen(review.at)}
      </p>
      {review.note && <p className="reviewed-meta">{review.note}</p>}
      {onRemove && (
        <ConfirmAction
          label="Remove review"
          question="Remove your review? The field goes back to waiting for a person."
          confirmLabel="Remove my review"
          className="btn btn-quiet"
          onConfirm={onRemove}
        />
      )}
    </div>
  )
}
