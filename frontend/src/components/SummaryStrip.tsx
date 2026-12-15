import { documentOutcome, documentSummary, STATE_LABELS } from '../lib/fields'
import type { DocumentResult } from '../types'

// The document at a glance: how many fields are in each state, how many checks failed, how many recovery attempts
// ran, and the overall outcome. Counts come from the server's summary; an older document is counted from its fields.
export function SummaryStrip({ doc }: { doc: DocumentResult }) {
  const s = documentSummary(doc)
  const { label, tone } = documentOutcome(doc)
  const figures: [string, number, string][] = [
    ['Fields', s.fields, 'all'],
    [STATE_LABELS.verified, s.verified, 'verified'],
    [STATE_LABELS.recovered, s.recovered, 'recovered'],
    [STATE_LABELS.pending_verification, s.pending_verification, 'pending'],
    [STATE_LABELS.needs_review, s.needs_review, 'review'],
    [STATE_LABELS.human_reviewed, s.human_reviewed, 'reviewed'],
  ]
  if (s.rejected > 0) figures.push([STATE_LABELS.rejected, s.rejected, 'rejected'])
  if (s.not_processed > 0) figures.push([STATE_LABELS.not_processed, s.not_processed, 'neutral'])
  figures.push(['Checks failed', s.validations_failed, s.validations_failed > 0 ? 'failed' : 'all'], ['Recovery attempts', s.recovery_attempts, 'all'])
  return (
    <section className="summary-strip" aria-label="Document summary">
      <p className="summary-outcome">
        Overall result <span className={`chip chip-${tone}`}>{label}</span>
      </p>
      <dl className="summary-figures">
        {figures.map(([name, n, kind]) => (
          <div key={name} className={`summary-figure summary-${kind}`}>
            <dt>{name}</dt>
            <dd>{n}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
