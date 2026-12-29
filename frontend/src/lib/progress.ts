import type { DocumentResult } from '../types'

// The six parts of a check. The server writes a line when each part really starts (backend app/jobs.py STAGES); nothing here is timed.
export const STAGES = [
  'Reading invoice information',
  'Examining the PDF and image structure',
  'Detecting possible manipulation',
  'Checking invoice consistency',
  'Verifying GST and QR information',
  'Preparing the final report',
]
export const STARTED = [
  'Examining the PDF and image structure', 'Looking for signs of editing', 'Checking that the invoice agrees with itself', 'Checking the GST number and QR code',
  'Preparing the report',
]
const FAILED = /^(.+): this check failed\. The other checks went on\.$/

type WithEvents = Pick<DocumentResult, 'events'> | null

export function stageOf(doc: WithEvents): number {
  const lines = new Set((doc?.events ?? []).map((e) => e.message))
  for (let i = STARTED.length - 1; i >= 0; i--) if (lines.has(STARTED[i])) return i + 1
  return 0
}

// Checks that broke off while the others went on, in the server's words.
export const failedChecks = (doc: WithEvents): string[] =>
  (doc?.events ?? []).flatMap((e) => FAILED.exec(e.message)?.[1] ?? [])
