import { stepText } from '../lib/fields'
import type { DocumentResult } from '../types'

export const FAILED_MESSAGE = 'The document could not be processed. Try uploading it again.'
const MAX_STEPS = 40

// What the agent is doing right now, from the document's own events: each step names the field, the method and what
// came of it, failed attempts included. A failed job shows one fixed sentence; the stored warning is never printed.
export function LiveSteps({ doc }: { doc: Pick<DocumentResult, 'processing' | 'events'> | null }) {
  if (doc?.processing === 'failed') return <p role="alert" className="form-error live-failed">{FAILED_MESSAGE}</p>
  const events = (doc?.events ?? []).slice(-MAX_STEPS)
  const started = doc?.processing === 'running' || events.length > 0
  return (
    <div className="live" aria-live="polite">
      <p role="status" className="live-status">
        <span className="progress" aria-hidden="true"><i /></span>
        {started ? 'The agent is reading and checking the invoice' : 'Waiting for the agent to start'}
      </p>
      {events.length > 0 && (
        <ol className="live-steps" aria-label="Agent steps">
          {events.map((e, i) => (
            <li key={i} className={i === events.length - 1 ? 'live-step live-current' : 'live-step'}>{stepText(e.message)}</li>
          ))}
        </ol>
      )}
    </div>
  )
}
