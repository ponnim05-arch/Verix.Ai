import { confidenceTitle, ESTIMATE_NOTE, fieldConfidence, LEVEL_WORDS, percent, signalLabel, signalValue } from '../lib/confidence'
import type { Confidence, FieldRecord } from '../types'

const FILLED: Record<Confidence['level'], number> = { high: 3, medium: 2, low: 1 }

// Three bars: how many are filled is the level, so the level is readable without colour.
function Bars({ level }: { level: Confidence['level'] }) {
  const filled = FILLED[level]
  return (
    <svg className="conf-bars" width="14" height="12" viewBox="0 0 14 12" aria-hidden="true" focusable="false">
      {[0, 1, 2].map((i) => (
        <rect key={i} x={i * 5} y={8 - i * 4} width="4" height={4 + i * 4} rx="1" fill={i < filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1" />
      ))}
    </svg>
  )
}

// Confidence is an estimate and a different thing from the verification status: it is drawn as an outlined
// meter (never green) and always says "estimate".
export function ConfidenceChip({ field }: { field: FieldRecord }) {
  const c = fieldConfidence(field)
  if (!c) {
    const read = field.original_value !== null || field.final_value !== null
    return <span className="conf conf-none">{read ? 'No confidence estimate' : 'No confidence (not read)'}</span>
  }
  return (
    <span className={`conf conf-${c.level}`} title={confidenceTitle(c)}>
      <Bars level={c.level} /> <strong>{percent(c.score)}</strong> <span>{LEVEL_WORDS[c.level]}</span> <span className="conf-est">estimate</span>
    </span>
  )
}

// The signals behind one estimate, as a list a person can read.
export function ConfidenceSignals({ confidence }: { confidence: Confidence }) {
  return (
    <div className="conf-signals">
      <p className="conf-signals-head">
        Estimated confidence <strong>{percent(confidence.score)}</strong> ({LEVEL_WORDS[confidence.level].toLowerCase()})
      </p>
      <ul>
        {confidence.signals.map((s) => (
          <li key={s.name}>
            <span className="conf-signal-name">{signalLabel(s.name)}</span>
            <span className="mono">{signalValue(s.value)}</span>
            <span className="muted-text">{s.note}</span>
          </li>
        ))}
      </ul>
      <p className="muted-text">{ESTIMATE_NOTE}</p>
    </div>
  )
}
