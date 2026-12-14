import { useEffect, useState } from 'react'
import { getDocument, imageUrl } from '../api'
import { FieldTable } from '../components/FieldTable'
import { SourceOverlay } from '../components/SourceOverlay'
import type { DocumentResult } from '../types'

export function ResultsPage({ docId, onBack }: { docId: string; onBack: () => void }) {
  const [doc, setDoc] = useState<DocumentResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)

  useEffect(() => {
    getDocument(docId).then(setDoc).catch((e: Error) => setError(e.message))
  }, [docId])

  if (error) return <p role="alert" className="error">{error}</p>
  if (!doc) return <p className="muted">Loading…</p>

  const count = (status: string) => doc.fields.filter((f) => f.status === status).length
  const focus = doc.fields.find((f) => f.field === selected) ?? doc.fields.find((f) => f.status === 'needs_review')

  return (
    <section>
      <div className="results-head">
        <div>
          <h1>{doc.filename}</h1>
          <p className="muted">
            {count('verified')} verified · {count('recovered_verified')} recovered · {count('needs_review')} need review
          </p>
        </div>
        <button type="button" className="primary" onClick={onBack}>Upload another</button>
      </div>
      {(doc.warnings ?? []).map((w) => <p key={w} className="warning">{w}</p>)}
      <div className="split">
        <div className="card">
          <SourceOverlay imageUrl={imageUrl(doc.id)} bbox={focus?.source?.bbox} />
        </div>
        <div className="card">
          <FieldTable fields={doc.fields} selected={focus?.field} onSelect={setSelected} />
          <h2>Checks</h2>
          <ul className="rules">
            {doc.rule_results.map((r) => (
              <li key={r.name} className={r.passed ? 'ok' : 'bad'}>{r.passed ? '✓' : '✗'} {r.name}: {r.detail}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}
