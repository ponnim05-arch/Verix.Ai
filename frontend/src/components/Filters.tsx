import type { ReviewStatus, Verdict } from '../apitypes'
import { REVIEWS, VERDICT_ORDER, VERDICTS } from '../lib/authenticity'
import { isFiltered, NO_FILTERS } from '../lib/records'
import type { Filters as Values } from '../lib/records'

// One row of filters, the same on the dashboard and in the history.
export function Filters({ value, onChange }: { value: Values; onChange: (next: Values) => void }) {
  const set = (patch: Partial<Values>) => onChange({ ...value, ...patch })
  return (
    <div className="filters" role="search">
      <div className="field-inline filter-text">
        <label htmlFor="filter-text">Search by invoice number or file name</label>
        <input id="filter-text" className="input" type="search" value={value.text} onChange={(e) => set({ text: e.target.value })} />
      </div>
      <div className="field-inline">
        <label htmlFor="filter-result">Result</label>
        <select id="filter-result" className="input" value={value.verdict} onChange={(e) => set({ verdict: e.target.value as Verdict | 'all' })}>
          <option value="all">All results</option>
          {VERDICT_ORDER.map((v) => <option key={v} value={v}>{VERDICTS[v].label}</option>)}
        </select>
      </div>
      <div className="field-inline">
        <label htmlFor="filter-review">Decision</label>
        <select id="filter-review" className="input" value={value.review} onChange={(e) => set({ review: e.target.value as ReviewStatus | 'all' })}>
          <option value="all">All decisions</option>
          {(Object.keys(REVIEWS) as ReviewStatus[]).map((r) => <option key={r} value={r}>{REVIEWS[r]}</option>)}
        </select>
      </div>
      <div className="field-inline">
        <label htmlFor="filter-from">From</label>
        <input id="filter-from" className="input" type="date" max={value.to || undefined} value={value.from} onChange={(e) => set({ from: e.target.value })} />
      </div>
      <div className="field-inline">
        <label htmlFor="filter-to">To</label>
        <input id="filter-to" className="input" type="date" min={value.from || undefined} value={value.to} onChange={(e) => set({ to: e.target.value })} />
      </div>
      {isFiltered(value) && <button type="button" className="btn btn-quiet" onClick={() => onChange(NO_FILTERS)}>Clear filters</button>}
    </div>
  )
}
