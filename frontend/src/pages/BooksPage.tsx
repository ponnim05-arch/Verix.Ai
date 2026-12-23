import { useCallback, useEffect, useState } from 'react'
import type { DragEvent } from 'react'
import { getProfile, importSpreadsheet, listEntries, setBusiness } from '../api'
import type { BusinessEntry, DocumentKind, ImportResult, Profile, Section } from '../apitypes'
import { useBatch } from '../batch-context'
import type { BatchItem } from '../batch-context'
import { UploadIcon } from '../components/Icons'
import { Link } from '../components/Link'
import { plural } from '../lib/fields'
import { formatDay, formatMoney } from '../lib/money'
import { useWorkspace } from '../workspace-context'

const KINDS: Record<DocumentKind, string> = {
  invoice: 'Invoice', credit_note: 'Credit note', debit_note: 'Debit note', proforma: 'Proforma or quotation',
}
const STATES: Record<BatchItem['state'], string> = { waiting: 'Waiting', reading: 'Reading', done: 'Read', failed: 'Not read' }

type Filter = 'all' | 'sale' | 'purchase' | 'unsorted' | 'left_out' | 'warning'
const FILTERS: { id: Filter; label: string; match: (e: BusinessEntry) => boolean }[] = [
  { id: 'all', label: 'All', match: () => true },
  { id: 'sale', label: 'Sales', match: (e) => e.section === 'sale' },
  { id: 'purchase', label: 'Purchases', match: (e) => e.section === 'purchase' },
  { id: 'unsorted', label: 'Not sorted', match: (e) => e.section === null },
  { id: 'left_out', label: 'Not counted', match: (e) => e.reason !== null },
  { id: 'warning', label: 'Worth a look', match: (e) => e.warning !== null },
]

function Drop({ section, title, hint }: { section: Section; title: string; hint: string }) {
  const { add } = useBatch()
  const [dragging, setDragging] = useState(false)
  const id = `drop-${section}`
  const take = (files: FileList | null) => files?.length && add([...files], section)
  return (
    <div>
      <input
        id={id} type="file" multiple className="visually-hidden drop-input" accept=".pdf,.png,.jpg,.jpeg"
        onChange={(e) => { take(e.target.files); e.target.value = '' }}
      />
      <label
        htmlFor={id}
        className={`dropzone dropzone-small${dragging ? ' dragging' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e: DragEvent) => { e.preventDefault(); setDragging(false); take(e.dataTransfer.files) }}
      >
        <UploadIcon />
        <span className="drop-title">{title}</span>
        <span className="drop-sub">{hint}</span>
      </label>
    </div>
  )
}

const describe = (r: ImportResult) => [
  `${plural(r.added, 'invoice')} added.`, r.already > 0 && `${r.already} already here.`, r.skipped_count > 0 && `${plural(r.skipped_count, 'row')} not used:`,
].filter(Boolean).join(' ')

function Spreadsheet({ onDone }: { onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<ImportResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  async function take(file: File | undefined, section: Section) {
    if (!file || busy) return
    setBusy(true)
    setResult(null)
    setError(null)
    try {
      setResult(await importSpreadsheet(file, section))
      onDone()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The file could not be read.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <details className="panel sheet">
      <summary>Add invoices from Excel or CSV</summary>
      <p className="muted-text">
        One row per item, with headings such as Date, Invoice No, Customer or Supplier, Item, Qty, Rate, Amount and GST. Amount is before tax.
        Dates are read as day, month, year.
      </p>
      <div className="actions">
        {(['sale', 'purchase'] as const).map((section) => (
          <span key={section}>
            <input id={`sheet-${section}`} type="file" className="visually-hidden drop-input" accept=".xlsx,.csv" disabled={busy} onChange={(e) => { void take(e.target.files?.[0], section); e.target.value = '' }} />
            <label htmlFor={`sheet-${section}`} className="btn btn-secondary">{section === 'sale' ? 'Choose a sales file' : 'Choose a purchases file'}</label>
          </span>
        ))}
      </div>
      <div role="status">
        {busy && <p>Reading the file.</p>}
        {result && <p>{describe(result)}</p>}
        {result && result.skipped.length > 0 && <ul className="sheet-skipped">{result.skipped.map((s) => <li key={s.row}>Row {s.row}: {s.reason}.</li>)}</ul>}
      </div>
      {error && <p role="alert" className="form-error">{error}</p>}
    </details>
  )
}

function Queue({ items, busy }: { items: BatchItem[]; busy: boolean }) {
  if (items.length === 0) return null
  const ended = items.filter((i) => i.state === 'done' || i.state === 'failed').length
  return (
    <section className="panel" aria-labelledby="queue-title">
      <h2 id="queue-title">{busy ? `Reading ${ended + 1} of ${items.length}` : `${plural(items.filter((i) => i.state === 'done').length, 'file')} read`}</h2>
      {busy && <p className="muted-text">Files are read one after another, about a minute each on the free server. You can use other pages, but keep this tab open.</p>}
      <ul className="queue">
        {items.map((i) => (
          <li key={i.key} className={`queue-${i.state}`}>
            <span className="queue-name">{i.name}</span>
            <span className="queue-state">{STATES[i.state]}{i.note && `. ${i.note}`}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

const load = () => Promise.all([listEntries(), getProfile()])

export function BooksPage() {
  const { items, busy, finished } = useBatch()
  const { refresh } = useWorkspace()
  const [entries, setEntries] = useState<BusinessEntry[] | null>(null)
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<Filter>('all')

  const show = useCallback(([list, who]: [BusinessEntry[], Profile | null]) => {
    setEntries([...list].reverse()) // newest first
    setProfile(who)
    setError(null)
  }, [])

  useEffect(() => {
    let live = true
    load()
      .then((loaded) => live && show(loaded))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : 'Could not load your invoices.'))
    if (finished > 0) void refresh() // a file from the queue ended: the library has a new document
    return () => {
      live = false
    }
  }, [show, refresh, finished])

  async function reload() {
    show(await load())
    await refresh()
  }

  async function change(entry: BusinessEntry, patch: Parameters<typeof setBusiness>[1]) {
    try {
      await setBusiness(entry.id, patch)
      show(await load()) // another copy or the report may now be judged differently
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That change was not saved.')
    }
  }

  const shown = entries?.filter(FILTERS.find((f) => f.id === filter)!.match) ?? []
  const currency = profile?.currency ?? 'INR'

  return (
    <>
      <header className="page-head">
        <h1>Sales and purchases</h1>
        <p className="muted-text">Put each invoice where it belongs. VERIX reads it, checks it, and adds it to your <Link to={{ name: 'business' }} className="text-link">business report</Link>.</p>
      </header>
      {profile === null && (
        <p className="notice">Add your <Link to={{ name: 'profile' }} className="text-link">business profile</Link> so VERIX can warn you when an invoice is in the wrong place.</p>
      )}
      <div className="drop-pair">
        <Drop section="sale" title="Sales" hint="Invoices you gave to customers. PDF, JPG or PNG; several at once." />
        <Drop section="purchase" title="Purchases" hint="Bills you got from suppliers. PDF, JPG or PNG; several at once." />
      </div>
      <Spreadsheet onDone={() => void reload()} />
      <Queue items={items} busy={busy} />
      {error && <p role="alert" className="form-error">{error}</p>}
      {entries === null && !error && <p className="muted-text">Loading your invoices.</p>}
      {entries?.length === 0 && items.length === 0 && <p className="muted-text">No invoices yet. Choose files above to start.</p>}
      {entries !== null && entries.length > 0 && (
        <section aria-labelledby="entries-title" className="entries">
          <div className="toolbar">
            <h2 id="entries-title">Your invoices</h2>
            <div className="chips" role="group" aria-label="Filter invoices">
              {FILTERS.map((f) => {
                const n = entries.filter(f.match).length
                return (
                  <button key={f.id} type="button" className="chip-btn" aria-pressed={filter === f.id} disabled={n === 0 && f.id !== 'all'} onClick={() => setFilter(f.id)}>
                    {f.label} {n}
                  </button>
                )
              })}
            </div>
          </div>
          <ul className="entry-list">
            {shown.map((e) => {
              const reading = e.processing === 'queued' || e.processing === 'running'
              return (
                <li key={e.id} className="entry">
                  <div className="entry-what">
                    <Link to={{ name: 'doc', id: e.id }} className="doc-link">{e.party ?? e.filename}</Link>
                    <span className="value-sub">{[e.party && e.filename, e.number && !e.filename.includes(e.number) && e.number, e.date && formatDay(e.date)].filter(Boolean).join(', ')}</span>
                    {e.reason && <span className="entry-reason">Not counted. {e.reason}.</span>}
                    {e.warning && <span className="entry-reason">{e.warning}{e.warning.endsWith('?') ? '' : '.'}</span>}
                    {e.reason && e.currency && e.currency !== currency && !reading && (
                      <button type="button" className="link-btn" onClick={() => void change(e, { currency })}>The amounts are in {currency}</button>
                    )}
                  </div>
                  <div className="entry-amount">
                    {e.net !== null && <span className="mono">{formatMoney(e.net, currency)}</span>}
                    {e.net !== null && <span className="value-sub">before tax</span>}
                  </div>
                  <div className="entry-sort">
                    <select className="input" aria-label={`Section of ${e.filename}`} value={e.section ?? ''} disabled={reading} onChange={(ev) => void change(e, { section: (ev.target.value || null) as Section | null })}>
                      <option value="">Not sorted</option>
                      <option value="sale">Sale</option>
                      <option value="purchase">Purchase</option>
                    </select>
                    <select className="input" aria-label={`Kind of ${e.filename}`} value={e.kind} disabled={reading} onChange={(ev) => void change(e, { kind: ev.target.value as DocumentKind })}>
                      {Object.entries(KINDS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                    </select>
                  </div>
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </>
  )
}
