import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { addExpense, deleteExpense, getProfit, joinProducts, keepApart, listExpenses, profitExportUrl, separateProduct } from '../api'
import type { Expense, ProfitReport, Statement } from '../apitypes'
import { ConfirmAction } from '../components/ConfirmAction'
import { DownloadLink } from '../components/DownloadLink'
import { Link } from '../components/Link'
import { ProfitChart } from '../components/ProfitChart'
import { plural } from '../lib/fields'
import { formatDay, formatMoney, longMonth, profitText } from '../lib/money'

const CATEGORIES = ['Rent', 'Salaries', 'Electricity', 'Transport', 'Repairs', 'Other']
const today = () => new Date().toISOString().slice(0, 10)
const positive = (amount: string) => amount.replace('-', '')
const isEmpty = (s: Statement) => [s.sales, s.purchases, s.stock, s.expenses].every((v) => Number(v) === 0)

// The same five columns for months and for years.
function StatementTable({ rows, currency, first }: { rows: (Statement & { key: string; name: string; note?: string })[]; currency: string; first: string }) {
  const money = (amount: string) => formatMoney(amount, currency)
  return (
    <div className="table-scroll">
      <table className="month-table">
        <thead>
          <tr><th scope="col">{first}</th><th scope="col">Sales</th><th scope="col">Purchases</th><th scope="col">Change in unsold stock</th><th scope="col">Expenses</th><th scope="col">Profit or loss</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className={isEmpty(r) ? 'month-empty' : undefined}>
              <th scope="row">{r.name}{r.note && <span className="value-sub">{r.note}</span>}</th>
              {isEmpty(r) ? <td colSpan={5}>Nothing recorded</td> : (
                <>
                  <td data-label="Sales">{money(r.sales)}</td>
                  <td data-label="Purchases">{money(r.purchases)}</td>
                  <td data-label="Stock">{Number(r.stock) > 0 && '+'}{money(r.stock)}</td>
                  <td data-label="Expenses">{money(r.expenses)}</td>
                  <td data-label="Result"><strong className={Number(r.profit) < 0 ? 'is-loss' : undefined}>{profitText(r.profit, currency)}</strong></td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Expenses({ expenses, report, onChange }: { expenses: Expense[]; report: ProfitReport; onChange: () => Promise<void> }) {
  const { currency } = report
  const [form, setForm] = useState({ date: today(), category: 'Rent', amount: '', note: '' })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const change = (patch: Partial<typeof form>) => { setForm({ ...form, ...patch }); setError(null) }

  async function submit(e: FormEvent) {
    e.preventDefault()
    const amount = form.amount.replace(/[,\s₹]/g, '')
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || Number(amount) === 0) return setError('Enter the amount as a number, such as 12000 or 499.50.')
    if (!form.category.trim() || !form.date) return setError('Enter a date and what the expense was for.')
    setBusy(true)
    try {
      await addExpense({ ...form, amount })
      setForm({ ...form, amount: '', note: '' })
      await onChange()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The expense was not saved.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel" aria-labelledby="expenses-title">
      <h2 id="expenses-title">Expenses</h2>
      <p className="muted-text">Add what the business pays that is not on a purchase bill, such as rent and salaries. It is taken off the profit.</p>
      {report.expense_categories.length > 0 && (
        <dl className="expense-sum" aria-label={`Expenses of ${report.label}`}>
          {report.expense_categories.map((c) => <div key={c.category}><dt>{c.category}</dt><dd>{formatMoney(c.amount, currency)}</dd></div>)}
        </dl>
      )}
      <form className="expense-form" onSubmit={(e) => void submit(e)}>
        <label>Date<input className="input" type="date" max={today()} value={form.date} onChange={(e) => change({ date: e.target.value })} /></label>
        <label>For<input className="input" list="categories" maxLength={60} value={form.category} onChange={(e) => change({ category: e.target.value })} /></label>
        <label>Amount<input className="input" inputMode="decimal" value={form.amount} onChange={(e) => change({ amount: e.target.value })} /></label>
        <label>Note (optional)<input className="input" maxLength={200} value={form.note} onChange={(e) => change({ note: e.target.value })} /></label>
        <button type="submit" className="btn btn-primary" disabled={busy}>Add expense</button>
      </form>
      <datalist id="categories">{CATEGORIES.map((c) => <option key={c} value={c} />)}</datalist>
      {error && <p role="alert" className="form-error">{error}</p>}
      {expenses.length > 0 && (
        <ul className="expense-list">
          {expenses.map((x) => (
            <li key={x.id}>
              <span>{formatDay(x.date)}</span>
              <span><strong>{x.category}</strong>{x.note && <span className="value-sub">{x.note}</span>}</span>
              <span className="mono">{formatMoney(x.amount, currency)}</span>
              <ConfirmAction label="Delete" ariaLabel={`Delete ${x.category} of ${formatDay(x.date)}`} question="Delete this expense?" confirmLabel="Delete" onConfirm={async () => { await deleteExpense(x.id); await onChange() }} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export function ProfitPage() {
  const [year, setYear] = useState<number | undefined>(undefined)
  const [data, setData] = useState<{ report: ProfitReport; expenses: Expense[] } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    const [report, expenses] = await Promise.all([getProfit(year), listExpenses()])
    return { report, expenses }
  }, [year])

  useEffect(() => {
    let live = true
    load()
      .then((loaded) => { if (live) { setData(loaded); setError(null) } })
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : 'Could not load the figures.'))
    return () => {
      live = false
    }
  }, [load])

  async function act(work: Promise<void>) {
    try {
      await work
      setData(await load())
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That was not saved.')
    }
  }

  const head = (
    <div>
      <h1>Profit and loss</h1>
      <p className="muted-text">What is left of your sales after purchases and expenses, for every month and every year.</p>
    </div>
  )
  if (!data) {
    return (
      <>
        <header className="page-head">{head}</header>
        {error ? <p role="alert" className="form-error">{error}</p> : <p className="muted-text">Working out the figures.</p>}
      </>
    )
  }
  const { report, expenses } = data
  const { totals, currency, label } = report
  const money = (amount: string) => formatMoney(amount, currency)
  const loss = Number(totals.profit) < 0
  const figures: [string, string][] = [
    ['Sales', totals.sales], ['Less purchases', totals.purchases],
    [Number(totals.stock) < 0 ? 'Less older stock sold' : 'Plus stock not sold yet', positive(totals.stock)], ['Less expenses', totals.expenses],
  ]
  const hasNotes = report.never_sold.length + report.short.length + report.unclear.length + report.left_out + report.joined.length > 0
  return (
    <>
      <header className="page-head page-head-row">
        {head}
        <div className="head-actions" role="group" aria-label="Year and downloads">
          <label className="year-pick">
            <span>Financial year</span>
            <select className="input" value={report.year} onChange={(e) => setYear(Number(e.target.value))}>
              {report.years.map((y) => <option key={y.year} value={y.year}>{y.label}</option>)}
            </select>
          </label>
          {!isEmpty(totals) && (
            <>
              <DownloadLink format="pdf" url={profitExportUrl('pdf', report.year)}>Download (PDF)</DownloadLink>
              <DownloadLink format="csv" url={profitExportUrl('csv', report.year)}>Download (CSV)</DownloadLink>
            </>
          )}
        </div>
      </header>
      {error && <p role="alert" className="form-error">{error}</p>}

      {isEmpty(totals) ? (
        <div className="empty">
          <h2>Nothing to work out for {label} yet</h2>
          <p className="muted-text">Upload your sales invoices and purchase bills, and the profit or loss appears here.</p>
          <Link to={{ name: 'books' }} className="btn btn-primary">Add sales and purchases</Link>
        </div>
      ) : (
        <>
          <dl className="figures business-figures profit-figures" aria-label={`Profit and loss of ${label}`}>
            {figures.map(([name, amount]) => <div key={name} className="figure"><dt>{name}</dt><dd>{money(amount)}</dd></div>)}
            <div className={`figure figure-result${loss ? ' is-loss' : ''}`}><dt>{loss ? 'Loss' : 'Profit'}</dt><dd>{money(positive(totals.profit))}</dd></div>
          </dl>
          <p className="muted-text figures-note">
            All before tax, from every sale and purchase that is counted. Goods you bought and still have are not a loss: their cost is added back when your invoices list the items and quantities.
          </p>

          {report.same.length > 0 && (
            <section className="panel" aria-labelledby="same-title">
              <h2 id="same-title">{report.same.length === 1 ? 'Is this the same product?' : 'Are these the same products?'}</h2>
              <p className="muted-text">You buy under one name and sell under the other. The answer changes the profit, so VERIX does not guess.</p>
              <ul className="same-list">
                {report.same.map(({ a, b }) => (
                  <li key={a.key}>
                    <span><strong>{a.name}</strong> and <strong>{b.name}</strong></span>
                    <span className="actions">
                      <button type="button" className="btn btn-secondary" aria-label={`${a.name} and ${b.name} are the same`} onClick={() => void act(joinProducts([...a.keys, ...b.keys], a.name))}>Same</button>
                      <button type="button" className="btn btn-quiet" aria-label={`${a.name} and ${b.name} are different`} onClick={() => void act(keepApart([a.key, b.key]))}>Different</button>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="panel" aria-labelledby="months-title">
            <h2 id="months-title">Month by month, {label}</h2>
            <ProfitChart months={report.months} currency={currency} />
            <StatementTable
              first="Month" currency={currency}
              rows={report.months.filter((m) => m.state !== 'future').map((m) => ({ ...m, key: m.month, name: longMonth(m.month), note: m.state === 'current' ? 'so far' : undefined }))}
            />
          </section>
        </>
      )}

      {report.years.some((y) => !isEmpty(y)) && (
        <section className="panel" aria-labelledby="years-title">
          <h2 id="years-title">Year by year</h2>
          <StatementTable first="Financial year" currency={currency} rows={report.years.map((y) => ({ ...y, key: y.label, name: y.label }))} />
        </section>
      )}

      <Expenses expenses={expenses} report={report} onChange={async () => setData(await load())} />

      {hasNotes && (
        <section className="panel notes" aria-labelledby="notes-title">
          <h2 id="notes-title">What these figures rest on</h2>
          {report.left_out > 0 && (
            <p>{plural(report.left_out, 'document')} {report.left_out === 1 ? 'is' : 'are'} not counted. You can see why in <Link to={{ name: 'books' }} className="text-link">Sales and purchases</Link>.</p>
          )}
          {report.short.length > 0 && <p>Your invoices show more sold than bought: {report.short.join(', ')}. If a purchase bill is missing, the real profit is lower.</p>}
          {report.unclear.length > 0 && <p>It cannot be worked out how much is left, so no stock is counted: {report.unclear.join(', ')}.</p>}
          {report.never_sold.length > 0 && (
            <details>
              <summary>{plural(report.never_sold.length, 'item')} bought but never sold under the same name</summary>
              <p className="muted-text">They are counted fully as a cost. If they are goods you still have for sale, the real profit is higher.</p>
              <dl className="expense-sum">{report.never_sold.map((g) => <div key={g.name}><dt>{g.name}</dt><dd>{money(g.value)}</dd></div>)}</dl>
            </details>
          )}
          {report.joined.map((j) => (
            <p key={j.id}>
              You said these are one product: {j.names.join(' and ')}.{' '}
              <button type="button" className="link-btn" aria-label={`Separate ${j.names.join(' and ')}`} onClick={() => void act(separateProduct(j.id))}>Separate them</button>
            </p>
          ))}
        </section>
      )}
    </>
  )
}
