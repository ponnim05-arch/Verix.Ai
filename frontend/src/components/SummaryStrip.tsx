import { documentOutcome, documentSummary, STATUS_LABELS } from '../lib/fields'
import type { DocumentResult } from '../types'

// The document at a glance: how many fields are in each status, how many checks failed, how many recovery attempts
// ran, and the overall outcome. Counts come from the server's summary.
export function SummaryStrip({ doc }: { doc: DocumentResult }) {
  const s = documentSummary(doc)
  const { label, tone } = documentOutcome(doc)
  const figures: [string, number, string][] = [
    ['Fields', s.fields, 'all'],
    [STATUS_LABELS.verified, s.verified, 'verified'],
    [STATUS_LABELS.healed, s.healed, 'healed'],
    [STATUS_LABELS.derived, s.derived, 'derived'],
    [STATUS_LABELS.from_history, s.from_history, 'history'],
    [STATUS_LABELS.not_recoverable, s.not_recoverable, s.not_recoverable > 0 ? 'unrecovered' : 'all'],
    ['Checks failed', s.validations_failed, s.validations_failed > 0 ? 'failed' : 'all'],
    ['Recovery attempts', s.attempts, 'all'],
  ]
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
