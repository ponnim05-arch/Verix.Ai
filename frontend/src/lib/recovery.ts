import { ApiError } from '../api'
import type { RecoverResponse } from '../apitypes'
import type { DocumentResult, FieldRecord } from '../types'
import { fieldLabel, needsPerson, plural } from './fields'

// Fields a confirming rule can settle: the inputs of the totals, date and GSTIN checks (RULE_INPUTS in backend/app/rules.py;
// gst_rate is a hint and confirms nothing). Invoice number and customer name have no such rule, so the server never retries them.
export const CONFIRMABLE_FIELDS: ReadonlySet<string> = new Set(['subtotal', 'tax', 'total', 'date', 'gstin'])

// A field a retry can work on: waiting for a machine verdict or a person, never reviewed by a person, with a recorded source
// region to re-read and a rule that could confirm a re-read. The server makes the final call (the other inputs must also be
// readable) and answers a request with nothing to do without using up a run.
export const canRetryField = (f: FieldRecord): boolean => needsPerson(f) && f.source != null && CONFIRMABLE_FIELDS.has(f.field)

export const recoverableFields = (doc: DocumentResult): FieldRecord[] => doc.fields.filter(canRetryField)

export type OutcomeKind = 'success' | 'partial' | 'none'
export interface RecoveryOutcome {
  kind: OutcomeKind
  message: string
}

// What a finished run did, read from the server's answer only. Nothing here decides whether a value is verified.
export function recoveryOutcome(before: DocumentResult, response: RecoverResponse): RecoveryOutcome {
  const { result } = response
  const recovered = response.recovered.length
  const names = response.recovered.map(fieldLabel).join(', ') // retried fields and the neighbours the rule then verified
  const byName = new Map(result.fields.map((f) => [f.field, f]))
  // reviewed-by-you fields are listed by the server as still needing review; a person has already looked at them
  const still = response.still_needs_review.filter((name) => {
    const f = byName.get(name)
    return !f || needsPerson(f)
  }).length
  if (recovered > 0 && still === 0) return { kind: 'success', message: `Recovered ${names}, verified by rule.` }
  if (recovered > 0) return { kind: 'partial', message: `Recovered ${names}; ${still} ${still === 1 ? 'still needs' : 'still need'} review.` }
  const had = new Set(before.fields.filter((f) => f.suggestion).map((f) => f.field))
  const fresh = result.fields.filter((f) => f.suggestion && !had.has(f.field)).length
  const ran = (result.recovery_runs ?? 0) > (before.recovery_runs ?? 0)
  let message = 'Nothing could be recovered — the original values are kept and sent to human review.'
  if (fresh > 0) message += ` ${plural(fresh, 'new machine suggestion')} waits for your decision (not verified).`
  if (!ran) message += ' No recovery run was used.'
  return { kind: 'none', message }
}

const UNCHANGED = 'The original values are unchanged.'

// A failed request never reads as success; the server's fixed sentence is kept and the state of the document is stated.
export function recoveryError(error: unknown): string {
  if (error instanceof ApiError) {
    // the server already says "the document was not changed" for a failed run (500) and "not found" for a missing one
    return [0, 409, 429, 503].includes(error.status) ? `${error.message} ${UNCHANGED}` : error.message
  }
  return `Recovery failed. ${UNCHANGED}`
}
