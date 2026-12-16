import { percent } from '../lib/confidence'
import { categoryLabel, fieldLabel, formatWhen, methodLabel, OUTCOME_LABELS, runLabel, VALIDATION_RESULT_LABELS, whyNotWorked } from '../lib/fields'
import type { RecoveryEvent } from '../types'
import { CheckIcon, CrossIcon, MinusIcon } from './Icons'

const OUTCOME_ICON = { recovered: CheckIcon, unsuccessful: CrossIcon, skipped: MinusIcon }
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
              const why = whyNotWorked(e)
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
                  {why && <p className="rt-why"><strong>Why it did not work:</strong> {why}</p>}
                </li>
              )
            })}
          </ol>
        </section>
      ))}
    </div>
  )
}
