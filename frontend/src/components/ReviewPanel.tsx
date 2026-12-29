import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useAccount } from '../account-context'
import { decideReview, getReview, requestReview } from '../api'
import type { Decision, ReviewView } from '../apitypes'
import { REVIEWS } from '../lib/authenticity'
import { formatWhen } from '../lib/fields'
import { useToast } from '../toast-context'

const CHOICES: { value: Decision; label: string }[] = [
  { value: 'accepted', label: 'Accept the invoice' },
  { value: 'rejected', label: 'Reject the invoice' },
  { value: 'ask_seller', label: 'Ask the seller for the original' },
]

// What a person decided. It stands beside the automatic result and never changes it.
export function ReviewPanel({ docId }: { docId: string }) {
  const toast = useToast()
  const { team } = useAccount()
  const [review, setReview] = useState<ReviewView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [choice, setChoice] = useState<Decision | null>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    getReview(docId).then((r) => live && setReview(r)).catch((e: Error) => live && setError(`The review could not be loaded. ${e.message}`))
    return () => { live = false }
  }, [docId])

  async function save(work: () => Promise<Omit<ReviewView, 'may_decide' | 'labels'>>, done: string) {
    setBusy(true)
    setError(null)
    try {
      const next = await work()
      setReview((r) => r && { ...r, ...next })
      setChoice(null)
      setNote('')
      toast(done)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Your decision could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    if (!choice) return setError('Choose one of the three decisions.')
    void save(() => decideReview(docId, choice, note.trim()), 'Decision saved.')
  }

  const shared = team?.space === 'organization'
  return (
    <section className="card" aria-labelledby="review-title">
      <h2 id="review-title">Your decision</h2>
      <p className="card-sub">A person decides. The automatic result above stays as it is.</p>
      {!review && !error && <p className="muted-text" role="status">Loading the review.</p>}
      {review && (
        <>
          <p className="review-now"><strong>{REVIEWS[review.status]}</strong></p>
          {review.entries.length > 0 && (
            <ol className="review-log">
              {[...review.entries].reverse().map((e, i) => (
                <li key={i}>
                  <strong>{e.label}</strong>
                  <span className="muted-text">{e.by}, {formatWhen(e.at)}. Automatic result then: {e.automatic}</span>
                  {e.note && <p>{e.note}</p>}
                </li>
              ))}
            </ol>
          )}
          {review.may_decide ? (
            <form onSubmit={submit} className="review-form">
              <fieldset>
                <legend className="visually-hidden">Decision</legend>
                {CHOICES.map((c) => (
                  <label key={c.value} className="choice">
                    <input type="radio" name="decision" value={c.value} checked={choice === c.value} onChange={() => { setChoice(c.value); setError(null) }} />
                    {c.label}
                  </label>
                ))}
              </fieldset>
              <label className="review-note">Note (optional)<textarea className="input" rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></label>
              <button type="submit" className="btn btn-secondary" disabled={busy}>Save decision</button>
            </form>
          ) : (
            <p className="muted-text">Somebody else in your organization decides on this invoice.</p>
          )}
          {shared && review.status !== 'waiting' && (
            <button type="button" className="text-button" disabled={busy} onClick={() => void save(() => requestReview(docId, note.trim()), 'Sent for review.')}>Send it to a reviewer</button>
          )}
        </>
      )}
      {error && <p role="alert" className="form-error">{error}</p>}
    </section>
  )
}
