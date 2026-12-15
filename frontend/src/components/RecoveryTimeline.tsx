import { percent } from '../lib/confidence'
import { categoryLabel, fieldLabel, formatWhen, methodLabel, OUTCOME_LABELS, runLabel, VALIDATION_RESULT_LABELS } from '../lib/fields'
import type { RecoveryEvent, Suggestion } from '../types'
import { CheckIcon, ClockIcon, CrossIcon, MinusIcon, PersonIcon } from './Icons'

const OUTCOME_ICON = { recovered: CheckIcon, unsuccessful: CrossIcon, awaiting_verification: ClockIcon, human_review_required: PersonIcon }
const RESULT_ICON = { passed: CheckIcon, failed: CrossIcon, not_checked: MinusIcon }

const confidenceChange = (before: number | null, after: number | null) =>
  before === null && after === null ? 'confidence not reported' : `${before === null ? 'not reported' : percent(before)} to ${after === null ? 'not reported' : percent(after)}`

function Value({ value }: { value: string | null }) {
  return value === null ? <span className="value-missing">Not read</span> : <code className="mono">{value}</code>
}

export function OutcomeBadge({ outcome }: { outcome: RecoveryEvent['outcome'] }) {
  const Icon = OUTCOME_ICON[outcome]
  return (
    <span className={`outcome outcome-${outcome}`}>
      <Icon />
      {OUTCOME_LABELS[outcome]}
    </span>
  )
}

function groupByRun(events: RecoveryEvent[]): [number, RecoveryEvent[]][] {
  const runs = new Map<number, RecoveryEvent[]>()
  for (const e of events) runs.set(e.run, [...(runs.get(e.run) ?? []), e])
  return [...runs.entries()].sort((a, b) => a[0] - b[0])
}

// What the recovery engine did, run by run: the error it found, the method it tried, what it read, and what that meant.
// A recovered value is only ever "awaiting verification" until a rule confirms it; a person still decides the rest.
export function RecoveryTimeline({ events, showField = false }: { events: RecoveryEvent[]; showField?: boolean }) {
  if (events.length === 0) return null
  return (
    <div className="recovery-timeline">
      {groupByRun(events).map(([run, list]) => (
        <section key={run} className="rt-run" aria-label={runLabel(run)}>
          <h4>{runLabel(run)}</h4>
          <ol>
            {list.map((e, i) => {
              const previous = list[i - 1]
              const sameDiagnosis = previous && previous.field === e.field && previous.diagnosis === e.diagnosis
              const Result = RESULT_ICON[e.validation_result]
              return (
                <li key={e.id} className="rt-event" aria-label={`Attempt ${e.attempt}, ${methodLabel(e.method)}${showField ? `, ${fieldLabel(e.field)}` : ''}`}>
                  <div className="rt-head">
                    <strong>Attempt {e.attempt}</strong>
                    <span className="rt-method">{methodLabel(e.method)}</span>
                    {showField && <span className="tl-field">{fieldLabel(e.field)}</span>}
                    <OutcomeBadge outcome={e.outcome} />
                    <time className="mono tl-time" dateTime={e.at}>{formatWhen(e.at)}</time>
                  </div>
                  {!sameDiagnosis && (
                    <p className="rt-diagnosis">
                      <span className="rt-category">{categoryLabel(e.error_category)}</span> {e.detected_error.replace(/\.$/, '')}. {e.diagnosis}
                    </p>
                  )}
                  <dl className="rt-facts">
                    <div>
                      <dt>Read</dt>
                      <dd><Value value={e.original_value} /> <span aria-hidden="true">→</span><span className="visually-hidden"> became </span> <Value value={e.recovered_value} /></dd>
                    </div>
                    <div>
                      <dt>Confidence</dt>
                      <dd className="mono">{confidenceChange(e.confidence_before, e.confidence_after)}</dd>
                    </div>
                    <div>
                      <dt>Rule check</dt>
                      <dd className={`rt-result rt-result-${e.validation_result}`}><Result />{VALIDATION_RESULT_LABELS[e.validation_result]}</dd>
                    </div>
                  </dl>
                </li>
              )
            })}
          </ol>
        </section>
      ))}
    </div>
  )
}

const SUGGESTION_RESULT: Record<Suggestion['validation'], string> = { passed: 'Passed', failed: 'Did not pass', not_checked: 'Not checked' }
const SUGGESTION_HOW: Record<Suggestion['method'], string> = {
  format_correction: 'Format correction',
  arithmetic: 'Arithmetic from verified amounts',
  reread: 'Re-read',
}

// A candidate the machine offers. It is never a final value: a rule has not confirmed it, only a person can accept it.
export function SuggestionNote({ suggestion }: { suggestion: Suggestion }) {
  return (
    <div className="suggestion">
      <p className="suggestion-head">Machine suggestion — not verified</p>
      <dl className="suggestion-facts">
        <dt>Suggestion value</dt>
        <dd><code className="mono suggestion-value">{suggestion.value}</code></dd>
        <dt>Basis</dt>
        <dd>{SUGGESTION_HOW[suggestion.method]}. {suggestion.basis}</dd>
      </dl>
      <p className={`suggestion-validation suggestion-${suggestion.validation}`}>Validation: {SUGGESTION_RESULT[suggestion.validation]}</p>
      <p className="muted-text">Only a person can accept it, and it is never counted as verified.</p>
    </div>
  )
}
