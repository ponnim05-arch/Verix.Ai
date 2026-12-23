import type { ReportMonth } from '../apitypes'
import { formatMoney, longMonth, shortMonth, ticks } from '../lib/money'

// Sales and purchases before tax, side by side per month. Each month is a button: it opens the invoices behind it in the
// table below, which also holds every number the chart shows.
export function MonthChart({ months, currency, selected, onSelect }: {
  months: ReportMonth[]
  currency: string
  selected: string | null
  onSelect: (month: string) => void
}) {
  const values = months.flatMap((m) => [Number(m.sales.net), Number(m.purchases.net)])
  const marks = ticks(Math.min(...values), Math.max(...values))
  const [low, high] = [marks[0], marks[marks.length - 1]]
  const at = (value: number) => ((value - low) / (high - low)) * 100 // percent of the height, from the bottom
  const bar = (value: number, series: 'sales' | 'purchases') => (
    <i
      className={`mc-bar mc-${series}${value < 0 ? ' mc-below' : ''}`}
      style={{ bottom: `${Math.min(at(value), at(0))}%`, height: `${Math.abs(at(value) - at(0))}%` }}
    />
  )
  return (
    <figure className="month-chart" aria-label="Sales and purchases by month, before tax">
      <figcaption className="mc-legend">
        <span><i className="mc-key mc-sales" /> Sales</span>
        <span><i className="mc-key mc-purchases" /> Purchases</span>
      </figcaption>
      <div className="mc-plot">
        <div className="mc-axis" aria-hidden="true">
          {marks.map((t) => <span key={t} style={{ bottom: `${at(t)}%` }}>{t.toLocaleString(currency === 'INR' ? 'en-IN' : 'en-US')}</span>)}
        </div>
        <div className="mc-area">
          {marks.map((t) => <i key={t} className={`mc-line${t === 0 ? ' mc-zero' : ''}`} style={{ bottom: `${at(t)}%` }} />)}
          {months.map((m) => {
            const [sales, purchases] = [formatMoney(m.sales.net, currency), formatMoney(m.purchases.net, currency)]
            const empty = m.sales.count + m.purchases.count === 0
            return (
              <button
                key={m.month} type="button" className="mc-month" disabled={empty} aria-pressed={selected === m.month}
                aria-label={`${longMonth(m.month)}: sales ${sales}, purchases ${purchases}`} onClick={() => onSelect(m.month)}
              >
                {bar(Number(m.sales.net), 'sales')}
                {bar(Number(m.purchases.net), 'purchases')}
                <span className="mc-name" aria-hidden="true">{shortMonth(m.month)}</span>
                {!empty && (
                  <span className="mc-tip" aria-hidden="true">
                    <span className="mc-tip-title">{longMonth(m.month)}</span>
                    <span><i className="mc-key mc-sales" /> <strong>{sales}</strong> sales</span>
                    <span><i className="mc-key mc-purchases" /> <strong>{purchases}</strong> purchases</span>
                  </span>
                )}
              </button>
            )
          })}
        </div>
      </div>
    </figure>
  )
}
