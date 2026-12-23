import { formatMoney } from '../lib/money'
import type { DocumentResult } from '../types'

// The lines of the invoice. A list is shown only when its amounts add up to the invoice, so there is no "unsure" state for
// an amount; a name that was hard to read says so.
export function ItemList({ doc }: { doc: DocumentResult }) {
  const items = doc.items ?? []
  if (items.length === 0 && !doc.items_note) return null
  const currency = doc.currency && /^[A-Z]{3}$/.test(doc.currency) ? doc.currency : 'INR'
  return (
    <section className="panel items" aria-labelledby="items-title">
      <h2 id="items-title">Items</h2>
      {items.length === 0 ? <p className="muted-text">{doc.items_note}</p> : (
        <>
          <p className="muted-text">These lines add up to the invoice. The value is each line&apos;s share before tax.</p>
          <div className="table-scroll">
            <table className="month-table item-table">
              <thead><tr><th scope="col">Item</th><th scope="col">Quantity</th><th scope="col">Rate</th><th scope="col">Value before tax</th></tr></thead>
              <tbody>
                {items.map((item, i) => (
                  <tr key={i}>
                    <th scope="row">{item.name}{item.sure === false && <span className="value-sub">hard to read</span>}</th>
                    <td data-label="Quantity">{item.quantity ? `${item.quantity}${item.unit ? ` ${item.unit}` : ''}` : 'Not known'}</td>
                    <td data-label="Rate">{item.rate ? formatMoney(item.rate, currency) : ''}</td>
                    <td data-label="Value">{formatMoney(item.net, currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
