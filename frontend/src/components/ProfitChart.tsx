import type { ProfitReport } from '../apitypes'
import { formatMoney, longMonth, profitText, shortMonth, ticks } from '../lib/money'

// One column per month: a profit stands above the line, a loss hangs below it. The table under it holds every number.
export function ProfitChart({ months, currency }: { months: ProfitReport['months']; currency: string }) {
  const values = months.map((m) => Number(m.profit))
  const marks = ticks(Math.min(...values), Math.max(...values))
  const [low, high] = [marks[0], marks[marks.length - 1]]
  const at = (value: number) => ((value - low) / (high - low)) * 100 // percent of the height, from the bottom
  return (
    <figure className="month-chart" aria-label="Profit or loss by month">
      <figcaption className="mc-legend">
        <span><i className="mc-key mc-profit" /> Profit</span>
        <span><i className="mc-key mc-loss" /> Loss</span>
      </figcaption>
      <div className="mc-plot" aria-hidden="true">
        <div className="mc-axis">
          {marks.map((t) => <span key={t} style={{ bottom: `${at(t)}%` }}>{t.toLocaleString(currency === 'INR' ? 'en-IN' : 'en-US')}</span>)}
        </div>
        <div className="mc-area">
          {marks.map((t) => <i key={t} className={`mc-line${t === 0 ? ' mc-zero' : ''}`} style={{ bottom: `${at(t)}%` }} />)}
          {months.map((m, i) => (
            <div key={m.month} className="mc-month mc-single">
              <i className={`mc-bar ${values[i] < 0 ? 'mc-loss mc-below' : 'mc-profit'}`} style={{ bottom: `${Math.min(at(values[i]), at(0))}%`, height: `${Math.abs(at(values[i]) - at(0))}%` }} />
              <span className="mc-name">{shortMonth(m.month)}</span>
              {m.state !== 'future' && (
                <span className="mc-tip">
                  <span className="mc-tip-title">{longMonth(m.month)}</span>
                  <strong>{profitText(m.profit, currency)}</strong>
                  <span>{formatMoney(m.sales, currency)} sales</span>
                  <span>{formatMoney(m.purchases, currency)} purchases</span>
                </span>
              )}
            </div>
          ))}
        </div>
      </div>
    </figure>
  )
}
