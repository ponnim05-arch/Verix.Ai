import { Fragment, useEffect, useState } from 'react'
import { getInsights, getReport, listEntries, reportExportUrl } from '../api'
import type { BusinessEntry, BusinessReport, Insight, MonthFigures, ReportMonth } from '../apitypes'
import { DownloadLink } from '../components/DownloadLink'
import { InsightList } from '../components/InsightList'
import { Link } from '../components/Link'
import { MonthChart } from '../components/MonthChart'
import { plural } from '../lib/fields'
import { formatChange, formatDay, formatMoney, longMonth } from '../lib/money'

const SECTIONS = { sale: 'Sale', purchase: 'Purchase' }

function Change({ figures }: { figures: MonthFigures }) {
  const parts = [
    figures.change.previous_month !== null && `${formatChange(figures.change.previous_month)} on the month before`,
    figures.change.last_year !== null && `${formatChange(figures.change.last_year)} on last year`,
  ].filter(Boolean)
  return parts.length > 0 ? <span className="value-sub">{parts.join(', ')}</span> : null
}

function Behind({ month, entries, currency }: { month: ReportMonth; entries: BusinessEntry[]; currency: string }) {
  const ids = new Set([...month.sales.ids, ...month.purchases.ids])
  return (
    <ul className="behind">
      {entries.filter((e) => ids.has(e.id)).map((e) => (
        <li key={e.id}>
          <Link to={{ name: 'doc', id: e.id }} className="text-link">{e.party ?? e.filename}</Link>
          <span className="muted-text">
            {[e.section && SECTIONS[e.section], e.kind === 'credit_note' && 'credit note', e.number, e.date && formatDay(e.date)].filter(Boolean).join(', ')}
          </span>
          <span className="mono behind-amount">{e.net !== null && formatMoney(e.net, currency)}</span>
        </li>
      ))}
    </ul>
  )
}

export function BusinessPage() {
  const [year, setYear] = useState<number | undefined>(undefined)
  const [data, setData] = useState<{ report: BusinessReport; entries: BusinessEntry[]; insights: Insight[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    Promise.all([getReport(year), listEntries(), getInsights(year).catch(() => [])])
      .then(([report, entries, insights]) => {
        if (!live) return
        setData({ report, entries, insights })
        setError(null)
      })
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : 'Could not load the report.'))
    return () => {
      live = false
    }
  }, [year])

  const head = (
    <div>
      <h1>Business report</h1>
      <p className="muted-text">What your checked invoices add up to{data?.report.business && <> for {data.report.business}</>}.</p>
    </div>
  )
  if (!data) {
    return (
      <>
        <header className="page-head">{head}</header>
        {error ? <p role="alert" className="form-error">{error}</p> : <p className="muted-text">Loading the report.</p>}
      </>
    )
  }

  const { report, entries, insights } = data
  const { totals, previous_year: before, currency } = report
  const money = (amount: string) => formatMoney(amount, currency)
  const toggle = (month: string) => setOpen(open === month ? null : month)
  const months = report.months.filter((m) => m.state !== 'future')
  const counted = totals.sales.count + totals.purchases.count
  const figures: [string, string][] = [
    ['Sales', totals.sales.net], ['Purchases', totals.purchases.net], ['Sales minus purchases', totals.difference],
    ['Tax on sales', totals.sales.tax], ['Tax on purchases', totals.purchases.tax],
  ]

  return (
    <>
      <header className="page-head page-head-row">
        {head}
        <div className="head-actions" role="group" aria-label="Year and downloads">
          <label className="year-pick">
            <span>Financial year</span>
            <select className="input" value={report.year} onChange={(e) => { setOpen(null); setYear(Number(e.target.value)) }}>
              {report.years.map((y) => <option key={y} value={y}>{y === report.year ? report.label : yearLabel(y, report)}</option>)}
            </select>
          </label>
          {counted > 0 && (
            <>
              <DownloadLink format="pdf" url={reportExportUrl('pdf', report.year)}>Download report (PDF)</DownloadLink>
              <DownloadLink format="csv" url={reportExportUrl('csv', report.year)}>Download invoices (CSV)</DownloadLink>
            </>
          )}
        </div>
      </header>
      {error && <p role="alert" className="form-error">{error}</p>}

      {counted === 0 ? (
        <div className="empty">
          <h2>Nothing to add up for {report.label} yet</h2>
          <p className="muted-text">Upload your sales invoices and purchase bills, and the figures appear here.</p>
          <Link to={{ name: 'books' }} className="btn btn-primary">Add sales and purchases</Link>
        </div>
      ) : (
        <>
          <dl className="figures business-figures">
            {figures.map(([label, amount]) => (
              <div key={label} className="figure"><dt>{label}</dt><dd>{money(amount)}</dd></div>
            ))}
          </dl>
          <p className="muted-text figures-note">
            Sales and purchases are before tax. Sales minus purchases is not profit: stock you have not sold and expenses such as rent are
            not in it. The profit is on the <Link to={{ name: 'profit' }} className="text-link">Profit and loss</Link> page. The tax is what the invoices print, not a tax return.
            {before.sales.count + before.purchases.count > 0 && <> In all of {before.label}: sales {money(before.sales.net)}, purchases {money(before.purchases.net)}.</>}
          </p>

          {insights.length > 0 && (
            <section className="panel" aria-labelledby="changed-title">
              <h2 id="changed-title">What changed</h2>
              <InsightList insights={insights} />
            </section>
          )}

          <section className="panel" aria-labelledby="months-title">
            <h2 id="months-title">Month by month</h2>
            <MonthChart months={report.months} currency={currency} selected={open} onSelect={toggle} />
            <div className="table-scroll">
              <table className="month-table">
                <thead>
                  <tr><th scope="col">Month</th><th scope="col">Sales</th><th scope="col">Purchases</th><th scope="col">Difference</th><th scope="col">Invoices</th></tr>
                </thead>
                <tbody>
                  {months.map((m) => {
                    const n = m.sales.count + m.purchases.count
                    return (
                      <Fragment key={m.month}>
                        <tr className={n === 0 ? 'month-empty' : undefined}>
                          <th scope="row">{longMonth(m.month)}{m.state === 'current' && <span className="value-sub">so far</span>}</th>
                          <td data-label="Sales">{m.sales.count > 0 ? money(m.sales.net) : 'None'}<Change figures={m.sales} /></td>
                          <td data-label="Purchases">{m.purchases.count > 0 ? money(m.purchases.net) : 'None'}<Change figures={m.purchases} /></td>
                          <td data-label="Difference">{n > 0 && money(m.difference)}</td>
                          <td className="month-show">
                            {n > 0 && (
                              <button type="button" className="link-btn" aria-expanded={open === m.month} aria-label={`${open === m.month ? 'Hide' : 'Show'} ${n} of ${longMonth(m.month)}`} onClick={() => toggle(m.month)}>
                                {open === m.month ? 'Hide' : 'Show'} {n}
                              </button>
                            )}
                          </td>
                        </tr>
                        {open === m.month && <tr className="behind-row"><td colSpan={5} className="behind-cell"><Behind month={m} entries={entries} currency={currency} /></td></tr>}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      {report.warnings.length > 0 && (
        <section className="panel" aria-labelledby="look-title">
          <h2 id="look-title">Counted, but worth a look</h2>
          <ul className="left-out">
            {report.warnings.map((w) => <li key={w.id}><Link to={{ name: 'doc', id: w.id }} className="text-link">{w.filename}</Link><span>{w.warning}</span></li>)}
          </ul>
        </section>
      )}
      {report.left_out.length > 0 && (
        <section className="panel" aria-labelledby="left-title">
          <h2 id="left-title">{plural(report.left_out.length, 'document')} not included</h2>
          <p className="muted-text">VERIX leaves an invoice out rather than guess. You can sort them in <Link to={{ name: 'books' }} className="text-link">Sales and purchases</Link>.</p>
          <ul className="left-out">
            {report.left_out.map((x) => <li key={x.id}><Link to={{ name: 'doc', id: x.id }} className="text-link">{x.filename}</Link><span>{x.reason}</span></li>)}
          </ul>
        </section>
      )}
    </>
  )
}

// Another year is labelled the way the shown one is: 2026 or 2026-27.
function yearLabel(year: number, report: BusinessReport): string {
  return report.label.includes('-') ? `${year}-${String((year + 1) % 100).padStart(2, '0')}` : String(year)
}
