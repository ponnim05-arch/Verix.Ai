import type { DocumentResult } from '../types'

export const STAGES = ['Reading the invoice', 'Checking the details', 'Looking for signs of editing']
// Written by the server when the last part starts (backend app/jobs.py).
export const EDITING_STARTED = 'Looking for signs of editing'

// Which of the three stages the job is in, from its own events: 0 while the page is read, 1 while values are checked and
// recovered, 2 from the moment the server says that it looks for editing.
export function stageOf(doc: Pick<DocumentResult, 'events'> | null): number {
  const events = doc?.events ?? []
  if (events.some((e) => e.message === EDITING_STARTED)) return 2
  return events.some((e) => e.kind === 'recovery' || e.kind === 'vision' || (e.kind === 'ocr' && e.field)) ? 1 : 0
}
