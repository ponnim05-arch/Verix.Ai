import { useEffect, useState } from 'react'
import { getProfile, keepApart, listProducts, saveProduct } from '../api'
import type { ProductRow, ProductUse } from '../apitypes'
import { Link } from '../components/Link'
import { plural } from '../lib/fields'
import { formatMoney } from '../lib/money'

const USES: Record<ProductUse, string> = { stock: 'Bought and sold', service: 'A service (no purchase cost)', own_use: 'For own use' }

const load = () => Promise.all([listProducts(), getProfile()])

export function ProductsPage() {
  const [data, setData] = useState<{ products: ProductRow[]; departments: string[]; currency: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')

  const show = ([list, profile]: Awaited<ReturnType<typeof load>>) => setData({ ...list, currency: profile?.currency ?? 'INR' })
  useEffect(() => {
    let live = true
    load()
      .then((loaded) => live && show(loaded))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : 'Could not load your products.'))
    return () => {
      live = false
    }
  }, [])

  async function act(work: () => Promise<void>) {
    try {
      await work()
      show(await load())
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That was not saved.')
    }
  }

  const change = (p: ProductRow, patch: Partial<Pick<ProductRow, 'department' | 'use'>>) =>
    act(() => saveProduct({ keys: p.names.map((n) => n.key), name: p.name, department: p.department, use: p.use, ...patch }))

  const join = (p: ProductRow, other: ProductRow) =>
    act(() => saveProduct({
      keys: [...p.names, ...other.names].map((n) => n.key), name: other.name,
      department: other.department ?? p.department, use: other.use !== 'stock' ? other.use : p.use,
    }))

  const products = data?.products ?? []
  const waiting = products.filter((p) => p.suggestion)
  const needle = query.trim().toLowerCase()
  const shown = products.filter((p) => !needle || p.names.some((n) => n.name.toLowerCase().includes(needle)) || (p.department ?? '').toLowerCase().includes(needle))
  const money = (amount: string) => formatMoney(amount, data?.currency ?? 'INR')

  return (
    <>
      <header className="page-head">
        <h1>Products</h1>
        <p className="muted-text">
          Everything on your counted invoices. Give a product a department once and VERIX remembers it for every invoice.
        </p>
      </header>
      {error && <p role="alert" className="form-error">{error}</p>}
      {!data && !error && <p className="muted-text">Loading your products.</p>}
      {data && products.length === 0 && (
        <div className="empty">
          <h2>No products yet</h2>
          <p className="muted-text">They appear when VERIX has read the item table of a sales invoice or a purchase bill.</p>
          <Link to={{ name: 'books' }} className="btn btn-primary">Add sales and purchases</Link>
        </div>
      )}
      {waiting.length > 0 && (
        <section className="panel" aria-labelledby="same-title">
          <h2 id="same-title">{waiting.length === 1 ? 'Is this the same product?' : 'Are these the same products?'}</h2>
          <p className="muted-text">VERIX needs to know, because the cost of what you sell comes from what you bought.</p>
          <ul className="same-list">
            {waiting.map((p) => {
              const other = products.find((o) => o.key === p.suggestion!.key)
              return other && (
                <li key={p.key}>
                  <span><strong>{p.name}</strong> and <strong>{other.name}</strong></span>
                  <span className="actions">
                    <button type="button" className="btn btn-secondary" aria-label={`${p.name} and ${other.name} are the same`} onClick={() => void join(p, other)}>Same</button>
                    <button type="button" className="btn btn-quiet" aria-label={`${p.name} and ${other.name} are different`} onClick={() => void act(() => keepApart([p.key, other.key]))}>Different</button>
                  </span>
                </li>
              )
            })}
          </ul>
        </section>
      )}
      {data && products.length > 0 && (
        <section className="entries" aria-labelledby="all-title">
          <div className="toolbar">
            <h2 id="all-title">{plural(products.length, 'product')}</h2>
            <div className="field-inline">
              <label htmlFor="product-search">Search by name or department</label>
              <input id="product-search" type="search" className="input" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>
          <datalist id="departments">{data.departments.map((d) => <option key={d} value={d} />)}</datalist>
          <ul className="entry-list">
            {shown.map((p) => (
              <li key={p.key} className="entry product">
                <div className="entry-what">
                  <strong>{p.name}</strong>
                  {p.names.length > 1 && <span className="value-sub">Also {p.names.filter((n) => n.name !== p.name).map((n) => n.name).join(', ')}</span>}
                </div>
                <dl className="product-sums">
                  <div><dt>Sold</dt><dd>{money(p.sold)}</dd></div>
                  <div><dt>Bought</dt><dd>{money(p.bought)}</dd></div>
                </dl>
                <div className="entry-sort">
                  <input
                    className="input" list="departments" placeholder="Department" maxLength={60} aria-label={`Department of ${p.name}`} defaultValue={p.department ?? ''}
                    onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
                    onBlur={(e) => { const next = e.target.value.trim(); if (next !== (p.department ?? '')) void change(p, { department: next || null }) }}
                  />
                  <select className="input" aria-label={`Use of ${p.name}`} value={p.use} onChange={(e) => void change(p, { use: e.target.value as ProductUse })}>
                    {Object.entries(USES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                  </select>
                </div>
              </li>
            ))}
          </ul>
          {shown.length === 0 && <p className="muted-text">No product matches.</p>}
        </section>
      )}
    </>
  )
}
