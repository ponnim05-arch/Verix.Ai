import { useId, useState } from 'react'
import type { FormEvent } from 'react'
import type { ReviewInput } from '../apitypes'
import { formatWhen } from '../lib/fields'
import type { FieldRecord } from '../types'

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
  const correct = (e: FormEvent) => {
    e.preventDefault()
    if (busy || !value.trim()) return
    void save({ decision: 'corrected', value: value.trim(), ...extra })
  }

  return (
    <form className="review-form" onSubmit={correct} data-review-form>
      {field.original_value !== null && (
        <div className="review-confirm">
          <button type="button" className="btn btn-secondary" data-focus disabled={busy} onClick={() => void confirm()}>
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
            data-focus={field.original_value === null ? true : undefined}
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

export function ReviewedNote({ field, onRemove }: { field: FieldRecord; onRemove?: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const review = field.review
  if (!review) return null

  async function remove() {
    if (!onRemove) return
    setBusy(true)
    setError(null)
    try {
      await onRemove()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not remove the review.')
      setBusy(false)
    }
  }

  return (
    <div className="reviewed-note">
      <div className="reviewed-line">
        <span className="reviewed-label">Your value (not machine-verified)</span>
        <span className="mono reviewed-value">{review.value}</span>
      </div>
      <p className="reviewed-meta">
        {review.decision === 'confirmed' ? 'You confirmed what the document reads.' : 'You entered a different value.'}{' '}
        {formatWhen(review.at)}
      </p>
      {review.note && <p className="reviewed-meta">{review.note}</p>}
      {onRemove && (
        <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => void remove()}>
          Remove review
        </button>
      )}
      {error && <p role="alert" className="form-error">{error}</p>}
    </div>
  )
}
