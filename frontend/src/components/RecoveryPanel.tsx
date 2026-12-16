import { fieldLabel, plural } from '../lib/fields'
import { recoverableFields } from '../lib/recovery'
import type { RecoveryControl } from '../lib/useRecovery'
import type { DocumentResult } from '../types'

export function Spinner() {
  return <span className="spinner" aria-hidden="true" />
}

// "Retry with Intelligent Recovery": re-reads the fields a machine could not verify. Whatever comes back is shown only
// as the server returns it; a value counts as recovered when a rule confirmed it, never because this page says so.
export function RecoveryPanel({ doc, control }: { doc: DocumentResult; control: RecoveryControl }) {
  const open = doc.fields.some((f) => f.status === 'needs_review')
  if (!open) return null
  const targets = recoverableFields(doc)
  const { running, elapsed, note } = control
  const mine = note && note.docId === doc.id ? note : null
  const wholeRun = running && control.target === null
  return (
    <section className="panel recovery-panel" aria-labelledby="recovery-title">
      <div className="recovery-text">
        <h2 id="recovery-title">Intelligent Recovery</h2>
        {targets.length > 0 ? (
          <p className="muted-text">
            Re-reads {plural(targets.length, 'field')} that could not be verified: {targets.map((f) => fieldLabel(f.field)).join(', ')}.
            A new reading is only kept when a rule confirms it; otherwise the original value stays and goes to a person.
          </p>
        ) : (
          <p className="muted-text">Nothing to retry: the fields left are already reviewed by you, have no source region to re-read, or no rule could confirm a new reading (invoice number, customer name).</p>
        )}
        <p className="muted-text recovery-runs">Recovery runs used: {doc.recovery_runs ?? 0}</p>
      </div>
      <div className="recovery-actions">
        <button
          type="button"
          className="btn btn-secondary"
          disabled={running || targets.length === 0}
          aria-busy={running ? true : undefined}
          onClick={() => void control.run()}
        >
          {wholeRun ? (<><Spinner />Recovering…</>) : 'Retry with Intelligent Recovery'}
        </button>
      </div>
      {running && (
        <div className="recovery-progress" role="status">
          <span className="progress" aria-hidden="true"><i /></span>
          <span>Recovering… {elapsed} s elapsed. This can take a while; keep this page open.</span>
        </div>
      )}
      {!running && mine && (
        mine.kind === 'error'
          ? <p role="alert" className="recovery-result recovery-error">{mine.message}</p>
          : <p className={`recovery-result recovery-${mine.kind}`}>{mine.message}</p>
      )}
    </section>
  )
}
