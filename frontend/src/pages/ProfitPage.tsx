import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { addExpense, deleteExpense, getProfit, getReport, listExpenses } from '../api'
import type { Expense, GroupRow, ProfitReport } from '../apitypes'
import { ConfirmAction } from '../components/ConfirmAction'
import { Link } from '../components/Link'
import { formatChange, formatDay, formatMoney, longMonth, shortMonth } from '../lib/money'

const CATEGORIES = ['Rent', 'Salaries', 'Electricity', 'Transport', 'Repairs', 'Other']
const today = () => new Date().toISOString().slice(0, 10)

// Twelve small columns, one per month: the shape of a department's year. The numbers are in the table beside them.
function Year({ row, months }: { row: GroupRow; months: string[] }) {
  const values = row.months.map(Number)
  const top = Math.max(...values, 0) || 1
  const text = months.map((m, i) => `${shortMonth(m)} ${row.months[i]}`).join(', ')
  return (
    <span className="spark" role="img" aria-label={`Sales by month: ${text}`} title={text}>
      {values.map((v, i) => <i key={months[i]} style={{ height: `${Math.max(v, 0) / top * 100}%` }} />)}
    </span>
  )
}

function Groups({ title, rows, report, id }: { title: string; rows: GroupRow[]; report: ProfitReport; id: string }) {
  const money = (amount: string) => formatMoney(amount, report.currency)
  return (
    <section className="panel" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {report.latest_month && <p className="muted-text">Rising or falling compares {longMonth(report.latest_month)} with the month before.</p>}
      <div className="table-scroll">
        <table className="month-table">
          <thead><tr><th scope="col">Name</th><th scope="col">Sales</th><th scope="col">Rising or falling</th><th scope="col">Year</th><th scope="col">Gross profit</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name}>
                <th scope="row">{r.name}</th>
                <td data-label="Sales">{money(r.sales)}</td>
                <td data-label="Change">{r.change.previous_month === null ? <span className="muted-text">Nothing to compare</span> : formatChange(r.change.previous_month)}</td>
                <td data-label="Year"><Year row={r} months={report.months} /></td>
                <td data-label="Profit">
                  {r.profit === null ? <span className="muted-text">Cost not known</span> : money(r.profit)}
                  {r.profit !== null && r.profit_on !== r.sales && <span className="value-sub">on {money(r.profit_on)} of the sales</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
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
      <p className="muted-text">What the business pays that is not on a purchase bill, such as rent and salaries. Net profit needs them.</p>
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
  const [data, setData] = useState<{ report: ProfitReport; expenses: Expense[]; years: { year: number; label: string }[] } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    const [report, expenses, business] = await Promise.all([getProfit(year), listExpenses(), getReport(year)])
    const short = report.label.includes('-')
    return { report, expenses, years: business.years.map((y) => ({ year: y, label: short ? `${y}-${String((y + 1) % 100).padStart(2, '0')}` : String(y) })) }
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

  const head = (
    <div>
      <h1>Profit and departments</h1>
      <p className="muted-text">What you earned on what you sold, and which parts of the business rise or fall.</p>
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
  const { report, expenses, years } = data
  const money = (amount: string) => formatMoney(amount, report.currency)
  const full = report.known_sales === report.sales
  return (
    <>
      <header className="page-head page-head-row">
        {head}
        <label className="year-pick">
          <span>Financial year</span>
          <select className="input" value={report.year} onChange={(e) => setYear(Number(e.target.value))}>
            {[...new Map([...years, { year: report.year, label: report.label }].map((y) => [y.year, y])).values()].map((y) => <option key={y.year} value={y.year}>{y.label}</option>)}
          </select>
        </label>
      </header>
      {error && <p role="alert" className="form-error">{error}</p>}
      <dl className="figures business-figures profit-figures">
        <div className="figure"><dt>Sales before tax</dt><dd>{money(report.sales)}</dd></div>
        <div className="figure"><dt>Cost of what was sold</dt><dd>{report.cost === null ? 'Not known' : money(report.cost)}</dd></div>
        <div className="figure"><dt>Gross profit</dt><dd>{report.gross_profit === null ? 'Not known' : money(report.gross_profit)}</dd></div>
        <div className="figure"><dt>Expenses</dt><dd>{money(report.expenses)}</dd></div>
        <div className="figure"><dt>Net profit</dt><dd>{report.net_profit === null ? 'Not known' : money(report.net_profit)}</dd></div>
      </dl>
      <p className="muted-text figures-note">
        The cost is what the sold goods had cost you, not everything you bought: stock you still have is not a loss.
        {!full && report.gross_profit !== null && <> The gross profit covers {money(report.known_sales)} of {money(report.sales)} sales.</>}
        {report.net_profit === null && Number(report.sales) !== 0 && <> The net profit appears when the cost of every sale is known.</>}
      </p>

      {report.departments.length === 0 ? (
        <div className="empty">
          <h2>No sales in {report.label} yet</h2>
          <p className="muted-text">Add sales invoices and purchase bills first. Then give your products a department.</p>
          <Link to={{ name: 'books' }} className="btn btn-primary">Add sales and purchases</Link>
        </div>
      ) : (
        <>
          <Groups title="Departments" id="departments-title" rows={report.departments} report={report} />
          {report.departments.some((d) => d.name === 'No department') && (
            <p className="notice">Some products have no department. You can give them one on the <Link to={{ name: 'products' }} className="text-link">Products</Link> page.</p>
          )}
          {report.products.length > 0 && <Groups title="Products" id="products-title" rows={report.products.slice(0, 20)} report={report} />}
          {report.products.length > 20 && <p className="muted-text">The 20 best-selling of {report.products.length} products are shown.</p>}
        </>
      )}
      {report.unknown.length > 0 && (
        <section className="panel" aria-labelledby="unknown-title">
          <h2 id="unknown-title">Sales with no known cost</h2>
          <p className="muted-text">They are left out of the profit rather than counted as free. Upload the purchase bill, or match the names on the <Link to={{ name: 'products' }} className="text-link">Products</Link> page.</p>
          <ul className="left-out">
            {report.unknown.map((u) => <li key={`${u.name} ${u.reason}`}><strong>{u.name}</strong><span>{u.reason}: {money(u.sales)} of sales</span></li>)}
          </ul>
        </section>
      )}
      <Expenses expenses={expenses} report={report} onChange={async () => setData(await load())} />
    </>
  )
}
