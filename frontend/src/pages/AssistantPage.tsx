import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { askBusiness, askGst, getInsights, getProfile, searchInvoices } from '../api'
import type { BusinessEntry, GstAnswer, Insight, RecordsAnswer, SearchResult } from '../apitypes'
import { InsightList } from '../components/InsightList'
import { Link } from '../components/Link'
import { formatDay, formatMoney } from '../lib/money'

type Topic = 'business' | 'gst' | 'invoices'
const TOPICS: Record<Topic, { tab: string; label: string; hint: string; examples: string[] }> = {
  business: { tab: 'My business', label: 'Ask about your files and reports', hint: 'Who is my best customer?', examples: ['Why did sales change last month?', 'Who is my best customer?', 'Am I making a profit?', 'Which invoices are not counted, and why?', 'What did I buy, and from whom?'] },
  gst: { tab: 'GST rules', label: 'Ask about GST', hint: 'When is an e-way bill needed?', examples: ['What is the due date of GSTR-3B?', 'What must be written on a tax invoice?', 'Who can use the composition scheme?'] },
  invoices: { tab: 'Find invoices', label: 'What are you looking for?', hint: 'office furniture', examples: ['office furniture', 'electricity', 'transport'] },
}
type Result =
  | { topic: 'business'; question: string; data: RecordsAnswer }
  | { topic: 'gst'; question: string; data: GstAnswer }
  | { topic: 'invoices'; question: string; data: SearchResult }

function Invoices({ entries, currency }: { entries: BusinessEntry[]; currency: string }) {
  return (
    <ul className="behind">
      {entries.map((e) => (
        <li key={e.id}>
          <Link to={{ name: 'doc', id: e.id }} className="text-link">{e.party ?? e.filename}</Link>
          <span className="muted-text">{[e.section === 'sale' ? 'Sale' : e.section === 'purchase' ? 'Purchase' : 'Not sorted', e.number, e.date && formatDay(e.date)].filter(Boolean).join(', ')}</span>
          <span className="mono behind-amount">{e.net !== null && formatMoney(e.net, currency)}</span>
        </li>
      ))}
    </ul>
  )
}

const cited = (answer: string) => new Set([...answer.matchAll(/\[(\d{1,2})\]/g)].map((m) => Number(m[1])))

function Passages({ sources, shown }: { sources: GstAnswer['sources']; shown: (n: number) => boolean }) {
  return (
    <ol className="passages">
      {sources.map((s, i) => shown(i + 1) && (
        <li key={i} value={i + 1} id={`passage-${i + 1}`}>
          <p><a href={s.url} target="_blank" rel="noreferrer" className="text-link">{s.source}</a> <span className="muted-text">as of {formatDay(s.as_of)}</span></p>
          {s.heading && <p><strong>{s.heading}</strong></p>}
          <p className="passage-text">{s.text}</p>
        </li>
      ))}
    </ol>
  )
}

const NeedsKey = ({ what }: { what: string }) => (
  <p className="notice">{what} needs an AI key. A free one works: add it in <Link to={{ name: 'settings' }} className="text-link">Settings</Link>. Everything else on this page works without it.</p>
)

// "[2]" in an answer points to the second passage under it.
function Cited({ text }: { text: string }) {
  return <p className="answer-text">{text.split(/(\[\d{1,2}\])/).map((part, i) => {
    const n = /^\[(\d{1,2})\]$/.exec(part)?.[1]
    return n ? <a key={i} href={`#passage-${n}`} className="cite" onClick={(e) => { e.preventDefault(); document.getElementById(`passage-${n}`)?.scrollIntoView({ block: 'center' }) }}>{part}</a> : part
  })}</p>
}

function Answer({ result, currency }: { result: Result; currency: string }) {
  if (result.topic === 'invoices') {
    const { entries, pending } = result.data
    if (entries.length === 0) return <p>No invoice about &ldquo;{result.question}&rdquo; was found.</p>
    return (
      <>
        <Invoices entries={entries} currency={currency} />
        {pending > 0 && <p className="muted-text">{pending} invoices were not looked at yet. Search again to include them.</p>}
      </>
    )
  }
  const { answer, problem, needs_key } = result.data
  if (result.topic === 'business') {
    const { facts, entries } = result.data
    return (
      <>
        {answer && <p className="answer-text">{answer}</p>}
        {facts.length > 0 && <ul className="facts">{facts.map((f) => <li key={f}>{f}</li>)}</ul>}
        {!answer && facts.length === 0 && entries.length === 0 && <p>VERIX could not match this question to your records. Ask about sales, profit, customers, suppliers, expenses or an invoice number.</p>}
        {!answer && facts.length > 0 && <p className="muted-text">Taken straight from your records, without an AI.</p>}
        {problem && <p className="form-error">The AI could not write an answer: {problem}.</p>}
        {needs_key && <p className="notice">For free questions in your own words, add an AI key in <Link to={{ name: 'settings' }} className="text-link">Settings</Link>. A free one works.</p>}
        {answer && <p className="muted-text">Written by an AI from your files and reports. VERIX checked its numbers against them; read it as a summary, not as advice.</p>}
        {entries.length > 0 && (
          <>
            <h3>Invoices in this answer</h3>
            <Invoices entries={entries} currency={currency} />
          </>
        )}
      </>
    )
  }
  const { found, sources } = result.data
  const used = cited(answer ?? '')
  const first = (n: number) => (answer ? used.has(n) : sources[n - 1].close) // the passages an answer cites, else the closest
  if (!found) {
    return (
      <>
        <p>No answer was found in the GST documents VERIX has, so it does not guess.</p>
        {sources.length > 0 && (
          <details className="more-passages">
            <summary>The closest passages</summary>
            <Passages sources={sources} shown={() => true} />
          </details>
        )}
      </>
    )
  }
  return (
    <>
      {answer && <Cited text={answer} />}
      {problem && <p className="form-error">No written answer: {problem}. These are the official passages.</p>}
      {needs_key && <NeedsKey what="A written answer" />}
      <h3>{answer ? 'Where this comes from' : 'What the official documents say'}</h3>
      <Passages sources={sources} shown={first} />
      {sources.some((_, i) => !first(i + 1)) && (
        <details className="more-passages">
          <summary>More passages that may help</summary>
          <Passages sources={sources} shown={(n) => !first(n)} />
        </details>
      )}
      {sources.every((s, i) => !first(i + 1) || s.source.startsWith('CGST')) && (
        <p className="notice">This is the law itself. The Government often sets a lower fee, rate or limit by notification, so check the current one on the GST portal.</p>
      )}
      <p className="muted-text">GST rules change. This is not professional tax advice: check with the GST portal or your accountant before you act on it.</p>
    </>
  )
}

export function AssistantPage() {
  const [topic, setTopic] = useState<Topic>('business')
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<Result | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [insights, setInsights] = useState<Insight[]>([])
  const [currency, setCurrency] = useState('INR')
  const asked = useRef(0)

  useEffect(() => {
    let live = true
    getInsights().then((s) => live && setInsights(s)).catch(() => {})
    getProfile().then((p) => live && p && setCurrency(p.currency)).catch(() => {})
    return () => {
      live = false
    }
  }, [])

  async function ask(text: string) {
    const q = text.trim()
    if (q.length < 3) return setError('Write a few words first.')
    const ticket = ++asked.current
    setQuestion(q)
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const next: Result = topic === 'business' ? { topic, question: q, data: await askBusiness(q) }
        : topic === 'gst' ? { topic, question: q, data: await askGst(q) }
          : { topic, question: q, data: await searchInvoices(q) }
      if (ticket === asked.current) setResult(next)
    } catch (e) {
      if (ticket === asked.current) setError(e instanceof Error ? e.message : 'No answer came back.')
    } finally {
      if (ticket === asked.current) setBusy(false)
    }
  }

  function choose(next: Topic) {
    asked.current++ // an answer still on its way belongs to the other topic
    setTopic(next)
    setQuestion('')
    setResult(null)
    setError(null)
    setBusy(false)
  }

  const t = TOPICS[topic]
  return (
    <>
      <header className="page-head">
        <h1>Assistant</h1>
        <p className="muted-text">Ask about your files, your reports or GST, or find an invoice by what it was for.</p>
      </header>
      <div className="chips topic-chips" role="group" aria-label="What to ask about">
        {(Object.keys(TOPICS) as Topic[]).map((id) => (
          <button key={id} type="button" className="chip-btn" aria-pressed={topic === id} onClick={() => choose(id)}>{TOPICS[id].tab}</button>
        ))}
      </div>
      <section className="panel ask" aria-label={t.tab}>
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); void ask(question) }}>
          <label htmlFor="question">{t.label}</label>
          <div className="ask-row">
            <input id="question" className="input" maxLength={300} autoComplete="off" placeholder={t.hint} value={question} onChange={(e) => setQuestion(e.target.value)} />
            <button type="submit" className="btn btn-primary" disabled={busy}>{topic === 'invoices' ? 'Find' : 'Ask'}</button>
          </div>
        </form>
        <div className="examples">
          {t.examples.map((x) => <button key={x} type="button" className="link-btn" disabled={busy} onClick={() => void ask(x)}>{x}</button>)}
        </div>
        <div className="answer" aria-live="polite">
          {busy && <p className="muted-text">{topic === 'invoices' ? 'Looking through your invoices.' : 'Looking it up.'}</p>}
          {error && <p role="alert" className="form-error">{error}</p>}
          {result && <Answer result={result} currency={currency} />}
        </div>
        {topic === 'business' && <p className="muted-text ask-privacy">To answer, the AI service you chose in Settings receives the text of your reports and invoices, including customer and supplier names, but no page images. Free AI services may keep what they are sent.</p>}
      </section>
      {topic === 'business' && insights.length > 0 && (
        <section className="panel" aria-labelledby="known-title">
          <h2 id="known-title">What VERIX worked out itself</h2>
          <InsightList insights={insights} />
        </section>
      )}
    </>
  )
}
