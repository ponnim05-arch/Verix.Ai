import { attemptLabel } from '../lib/fields'
import type { FieldRecord } from '../types'

const confidenceText = (confidence: number | null) =>
  confidence === null ? 'confidence not reported' : `confidence ${confidence.toFixed(2)}`

// Before and after for one field: what was first read, every recovery attempt, and what the machine could stand behind.
export function RecoveryTrail({ field }: { field: FieldRecord }) {
  const history = field.recovery_history ?? []
  return (
    <ol className="trail" aria-label="Recovery trail">
      <li>
        <span className="trail-label">Original reading</span>
        <span className="mono trail-value">{field.original_value ?? 'Not read'}</span>
      </li>
      {history.map((a) => (
        <li key={a.attempt}>
          <span className="trail-label">{`Attempt ${a.attempt}, ${attemptLabel(a.method)}`}</span>
          <span className="mono trail-value">{a.result ?? (a.method === 'derive' ? 'No answer' : a.method === 'history' ? 'No match' : 'No reading')}</span>
          <span className="trail-meta">{confidenceText(a.confidence)}</span>
        </li>
      ))}
      <li className="trail-final">
        <span className="trail-label">Final</span>
        {field.final_value !== null ? (
          <span className="mono trail-value">{field.final_value}</span>
        ) : (
          <span className="trail-value value-missing">Not verified</span>
        )}
      </li>
    </ol>
  )
}
