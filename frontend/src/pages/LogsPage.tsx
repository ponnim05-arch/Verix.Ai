import { useEffect, useState } from 'react'
import { getDocument } from '../api'
import { KindIcon } from '../components/Icons'
import { Link } from '../components/Link'
import { RecoveryTimeline } from '../components/RecoveryTimeline'
import { RecoveryTrail } from '../components/RecoveryTrail'
import { KIND_LABELS, fieldLabel, formatClock, formatWhen, timelineClass } from '../lib/fields'
import type { DocumentResult, Kind } from '../types'
import { useWorkspace } from '../workspace-context'

export function LogsPage() {
  const { loaded, summaries } = useWorkspace()
  const [chosen, setChosen] = useState<string | null>(null)
  const [fetched, setFetched] = useState<{ id: string; doc?: DocumentResult; error?: string } | null>(null)
  const [kind, setKind] = useState<Kind | 'all'>('all')
  const id = chosen ?? summaries[0]?.id ?? null // the list is newest first

  useEffect(() => {
    if (!id) return
    let live = true
    getDocument(id)
      .then((doc) => live && setFetched({ id, doc }))
      .catch((e: Error) => live && setFetched({ id, error: e.message }))
    return () => {
      live = false
    }
  }, [id])

  const current = fetched?.id === id ? fetched : null
  const doc = current?.doc ?? null
  const error = current?.error ?? null

  const events = doc?.events ?? []
  const kinds = [...new Set(events.map((e) => e.kind))]
  const shown = kind === 'all' ? events : events.filter((e) => e.kind === kind)
  const recoveryEvents = doc?.recovery_events ?? []
  // a field with recorded recovery events gets the timeline; an older document keeps the plain trail
  const withAttempts = (doc?.fields ?? []).filter((f) => (f.recovery_history ?? []).length > 0 || recoveryEvents.some((e) => e.field === f.field))

  return (
    <>
      <header className="page-head page-head-row">
        <div>
          <h1>Recovery logs</h1>
          <p className="muted-text">What VERIX did to one document, in order, and how each uncertain field was re-read.</p>
        </div>
        {summaries.length > 0 && (
          <div className="field-inline">
            <label htmlFor="log-doc">Document</label>
            <select id="log-doc" className="input" value={id ?? ''} onChange={(e) => { setChosen(e.target.value); setKind('all') }}>
              {summaries.map((s) => <option key={s.id} value={s.id}>{s.filename}, {formatWhen(s.created_at)}</option>)}
            </select>
          </div>
        )}
      </header>

      {loaded && summaries.length === 0 && (
        <div className="empty">
          <h2>No logs yet</h2>
          <p className="muted-text">Every checked invoice gets a timeline here.</p>
          <Link to={{ name: 'upload' }} className="btn btn-primary">Check an invoice</Link>
        </div>
      )}
      {error && <p role="alert" className="form-error">{error}</p>}
      {doc && (
        <div className="logs-grid">
          <section className="panel" aria-labelledby="timeline-title">
            <div className="panel-head">
              <h2 id="timeline-title">Timeline</h2>
              {kinds.length > 1 && (
                <div className="chips" role="group" aria-label="Filter by kind">
                  <button type="button" className="chip-btn" aria-pressed={kind === 'all'} onClick={() => setKind('all')}>All</button>
                  {kinds.map((k) => (
                    <button key={k} type="button" className="chip-btn" aria-pressed={kind === k} onClick={() => setKind(k)}>{KIND_LABELS[k]}</button>
                  ))}
                </div>
              )}
            </div>
            {shown.length === 0 ? (
              <p className="muted-text">No events were recorded for this document{kind !== 'all' ? ' of this kind' : ''}.</p>
            ) : (
              <ol className="timeline">
                {shown.map((e, i) => (
                  <li key={`${e.at}-${i}`} className={timelineClass(e)}>
                    <span className="tl-icon"><KindIcon kind={e.kind} /></span>
                    <div>
                      <p className="tl-head">
                        <span className="tl-kind">{KIND_LABELS[e.kind]}</span>
                        {e.field && <span className="tl-field">{fieldLabel(e.field)}</span>}
                        <time className="mono tl-time" dateTime={e.at}>{formatClock(e.at)}</time>
                      </p>
                      <p>{e.message}</p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
          <section className="panel" aria-labelledby="attempts-title">
            <h2 id="attempts-title">Recovery attempts</h2>
            {withAttempts.length === 0 ? (
              <p className="muted-text">No field needed a second look. Nothing was re-read.</p>
            ) : (
              withAttempts.map((f) => (
                <div key={f.field} className="attempt-block">
                  <h3>{fieldLabel(f.field)}</h3>
                  {recoveryEvents.some((e) => e.field === f.field) ? (
                    <RecoveryTimeline events={recoveryEvents.filter((e) => e.field === f.field)} />
                  ) : (
                    <RecoveryTrail field={f} />
                  )}
                </div>
              ))
            )}
          </section>
        </div>
      )}
    </>
  )
}
