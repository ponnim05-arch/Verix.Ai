import type { Period } from '../lib/records'

const UNIT = { day: 'day', week: 'week', month: 'month' }

// How many invoices were checked per day, week or month, and how many of them were flagged. Counts, nothing estimated.
export function TrendChart({ periods, unit }: { periods: Period[]; unit: keyof typeof UNIT }) {
  const top = Math.max(1, ...periods.map((p) => p.flagged + p.other))
  const step = Math.max(1, Math.ceil(top / 4))
  const high = Math.ceil(top / step) * step
  const marks = Array.from({ length: high / step + 1 }, (_, i) => i * step)
  const every = Math.ceil(periods.length / 8) // labels that fit
  return (
    <figure className="trend" aria-label={`Invoices checked per ${UNIT[unit]}`}>
      <figcaption>
        <span><i className="trend-key trend-flagged" /> Flagged (edited, AI-made or suspicious)</span>
        <span><i className="trend-key trend-other" /> Not flagged</span>
      </figcaption>
      <div className="trend-plot">
        <div className="trend-axis" aria-hidden="true">{marks.map((m) => <span key={m} style={{ bottom: `${(m / high) * 100}%` }}>{m}</span>)}</div>
        <div className="trend-area">
          {marks.map((m) => <i key={m} className="trend-line" style={{ bottom: `${(m / high) * 100}%` }} aria-hidden="true" />)}
          <ul>
            {periods.map((p, i) => (
              <li key={p.start} tabIndex={0} aria-label={`${unit === 'week' ? 'Week from ' : ''}${p.label}: ${p.flagged + p.other} checked, ${p.flagged} flagged`}>
                <span className="trend-bar" aria-hidden="true">
                  {p.flagged > 0 && <i className="trend-flagged" style={{ height: `${(p.flagged / high) * 100}%` }} />}
                  {p.other > 0 && <i className="trend-other" style={{ height: `${(p.other / high) * 100}%` }} />}
                </span>
                {i % every === 0 && <span className="trend-name" aria-hidden="true">{p.label}</span>}
                <span className="trend-tip" aria-hidden="true"><strong>{unit === 'week' ? `Week from ${p.label}` : p.label}</strong>{p.flagged + p.other} checked, {p.flagged} flagged</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </figure>
  )
}
