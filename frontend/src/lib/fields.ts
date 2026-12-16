import type { DocumentSummary } from '../apitypes'
import type { DocumentResult, FieldRecord, Kind, RecoveryEvent, Summary, Validation2 } from '../types'

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: 'Invoice number',
  date: 'Date',
  customer_name: 'Customer',
  subtotal: 'Subtotal',
  tax: 'GST',
  total: 'Total',
  gstin: 'GSTIN',
}

export const fieldLabel = (field: string) => FIELD_LABELS[field] ?? field

export type Method = RecoveryEvent['method']

export const METHOD_LABELS: Record<Method, string> = {
  ocr: 'OCR read',
  enhance_reocr: 'Enhanced re-read',
  alt_ocr: 'Enlarged re-read',
  vision_model: 'Vision model',
  preprocess_contrast: 'Contrast boost',
  preprocess_deskew: 'Deskew',
  preprocess_binarize: 'Black-and-white re-read',
  format_correction: 'Format correction',
  arithmetic: 'Arithmetic check',
}

// A method key the server may add later still shows as itself rather than as "undefined".
export const methodLabel = (method: string): string => (METHOD_LABELS as Record<string, string>)[method] ?? method

export const CATEGORY_LABELS: Record<RecoveryEvent['error_category'], string> = {
  ocr_misread: 'Characters misread',
  arithmetic_mismatch: 'Amounts do not add up',
  invalid_format: 'Wrong format',
  missing_value: 'Value missing',
  low_confidence: 'Low confidence',
  unreadable_region: 'Region unreadable',
}

export const categoryLabel = (category: string): string => (CATEGORY_LABELS as Record<string, string>)[category] ?? category

export const OUTCOME_LABELS: Record<RecoveryEvent['outcome'], string> = {
  recovered: 'Recovery successful',
  unsuccessful: 'Attempted but unsuccessful',
  awaiting_verification: 'Awaiting verification',
  human_review_required: 'Human review required',
}

export const CHECK_LABELS: Record<Validation2['status'], string> = {
  passed: 'Passed',
  failed: 'Failed',
  not_applicable: 'Not applicable',
}

export const runLabel = (run: number) => (run === 0 ? 'Initial processing' : `Retry ${run}`)

export const VALIDATION_RESULT_LABELS: Record<RecoveryEvent['validation_result'], string> = {
  passed: 'Passed',
  failed: 'Did not pass',
  not_checked: 'Not checked',
}

// ---- field states -------------------------------------------------------------------------------------------------
// One place decides how a field is named and coloured. Only the server's own status can make a field green: a state
// that claims verified or recovered on a needs_review field is ignored.

export type StateName = NonNullable<FieldRecord['state']>
export type Tone = 'verified' | 'recovered' | 'pending' | 'review' | 'reviewed' | 'rejected' | 'neutral'

export const STATE_LABELS: Record<StateName, string> = {
  verified: 'Verified',
  recovered: 'Recovered — verified by rule',
  pending_verification: 'Recovered — Pending Verification',
  needs_review: 'Needs Human Review',
  human_reviewed: 'Reviewed by you',
  rejected: 'Rejected',
  not_processed: 'Not Processed',
}

const STATE_TONES: Record<StateName, Tone> = {
  verified: 'verified',
  recovered: 'recovered',
  pending_verification: 'pending',
  needs_review: 'review',
  human_reviewed: 'reviewed',
  rejected: 'rejected',
  not_processed: 'neutral',
}

type StateInput = Pick<FieldRecord, 'status'> & Partial<Pick<FieldRecord, 'state' | 'review' | 'suggestion'>>

export function fieldState(f: StateInput): StateName {
  if (f.status === 'verified') return 'verified'
  if (f.status === 'recovered_verified') return 'recovered'
  if (f.state && f.state !== 'verified' && f.state !== 'recovered') return f.state
  if (f.review) return f.review.decision === 'rejected' ? 'rejected' : 'human_reviewed'
  return f.suggestion ? 'pending_verification' : 'needs_review'
}

export const stateLabel = (f: StateInput): string => STATE_LABELS[fieldState(f)]
export const stateTone = (f: StateInput): Tone => STATE_TONES[fieldState(f)]

export interface Counts {
  verified: number
  recovered: number
  pending: number // a machine suggestion waits for a rule or a person
  needsReview: number // still waiting for a person
  reviewed: number // a person looked; still not machine-verified
  rejected: number
  notProcessed: number
}

// A human review never changes the status: reviewed fields stay needs_review on the server.
export const isReviewed = (f: FieldRecord) => f.status === 'needs_review' && !!f.review
export const needsPerson = (f: FieldRecord) => f.status === 'needs_review' && !f.review

const NO_COUNTS: Counts = { verified: 0, recovered: 0, pending: 0, needsReview: 0, reviewed: 0, rejected: 0, notProcessed: 0 }

export function countFields(fields: FieldRecord[]): Counts {
  const counts = { ...NO_COUNTS }
  for (const f of fields) {
    switch (fieldState(f)) {
      case 'verified': counts.verified += 1; break
      case 'recovered': counts.recovered += 1; break
      case 'pending_verification': counts.pending += 1; break
      case 'human_reviewed': counts.reviewed += 1; break
      case 'rejected': counts.rejected += 1; break
      case 'not_processed': counts.notProcessed += 1; break
      default: counts.needsReview += 1
    }
  }
  return counts
}

// The stored counts do not know about reviews; a fetched document does.
export function summaryCounts(summary: DocumentSummary, doc?: DocumentResult): Counts {
  if (doc) return countFields(doc.fields)
  return { ...NO_COUNTS, verified: summary.verified, recovered: summary.recovered, needsReview: summary.needs_review }
}

// The document's own summary when the server sent one; older documents are counted from their fields.
export function documentSummary(doc: DocumentResult): Summary {
  if (doc.summary) return doc.summary
  const c = countFields(doc.fields)
  return {
    fields: doc.fields.length,
    verified: c.verified,
    recovered: c.recovered,
    pending_verification: c.pending,
    needs_review: c.needsReview,
    human_reviewed: c.reviewed,
    rejected: c.rejected,
    not_processed: c.notProcessed,
    validations_failed: (doc.validations ?? []).filter((v) => v.status === 'failed').length,
    recovery_attempts: (doc.recovery_events ?? []).length,
  }
}

type Outcome = NonNullable<DocumentResult['outcome']>
const OUTCOMES: Record<Outcome, { label: string; tone: Tone }> = {
  verified: { label: 'Verified', tone: 'verified' },
  recovered: { label: 'Recovered', tone: 'recovered' },
  needs_review: { label: 'Needs Human Review', tone: 'review' },
  not_processed: { label: 'Not Processed', tone: 'neutral' },
}

export const outcomeInfo = (outcome: Outcome) => ({ outcome, ...OUTCOMES[outcome] })

export function documentOutcome(doc: DocumentResult): { outcome: Outcome; label: string; tone: Tone } {
  let outcome = doc.outcome
  if (!outcome) {
    const c = countFields(doc.fields)
    const open = c.pending + c.needsReview + c.reviewed + c.rejected + c.notProcessed
    if (doc.fields.length === 0 || c.notProcessed === doc.fields.length) outcome = 'not_processed'
    else if (open > 0) outcome = 'needs_review'
    else outcome = c.recovered > 0 ? 'recovered' : 'verified'
  }
  return outcomeInfo(outcome)
}

const when = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
const clock = new Intl.DateTimeFormat('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })

export function formatWhen(iso: string | undefined | null): string {
  const date = iso ? new Date(iso) : null
  return date && !Number.isNaN(date.getTime()) ? when.format(date) : 'Unknown time'
}

export function formatClock(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : clock.format(date)
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

export function ribbonText(counts: Partial<Counts>): string {
  const c = { ...NO_COUNTS, ...counts }
  if (c.verified + c.recovered + c.pending + c.needsReview + c.reviewed + c.rejected + c.notProcessed === 0) return 'No fields read'
  const parts = [`${c.verified} verified`, `${c.recovered} recovered`]
  if (c.pending > 0) parts.push(`${c.pending} pending verification`)
  parts.push(`${c.needsReview} ${c.needsReview === 1 ? 'needs' : 'need'} review`)
  if (c.reviewed > 0) parts.push(`${c.reviewed} reviewed by you`)
  if (c.rejected > 0) parts.push(`${c.rejected} rejected`)
  if (c.notProcessed > 0) parts.push(`${c.notProcessed} not processed`)
  return parts.join(', ')
}

// Class of a timeline row. A rule event is coloured by the rule's outcome (the server writes "<label> passed:" or
// "<label> failed:"); the closing "Verification finished" summary is neutral. Only a passed rule is ever green.
export function timelineClass(event: { kind: string; message: string }): string {
  const base = `tl-${event.kind}`
  if (event.kind !== 'rule') return base
  if (/ passed: /.test(event.message)) return `${base} tl-rule-passed`
  if (/ failed: /.test(event.message)) return `${base} tl-rule-failed`
  return base
}

export const KIND_LABELS: Record<Kind, string> = {
  upload: 'Upload',
  ocr: 'Text read',
  rule: 'Rule check',
  recovery: 'Recovery',
  vision: 'Vision model',
  review: 'Review',
  export: 'Export',
}

// The fields that caused a failed check. An older payload has no failing_fields: then every listed field counts.
export function failingFields(v: Validation2): string[] {
  if (v.status !== 'failed') return []
  return v.failing_fields && v.failing_fields.length > 0 ? v.failing_fields : v.fields
}

const CHECK_ORDER: Record<Validation2['status'], number> = { failed: 0, passed: 1, not_applicable: 2 }
const SEVERITY_ORDER: Record<Validation2['severity'], number> = { error: 0, warning: 1, info: 2 }

// Failed checks first (errors before warnings), then passed, then the ones that do not apply. Stable inside each group.
export function sortValidations(validations: Validation2[]): Validation2[] {
  return validations
    .map((v, i) => ({ v, i }))
    .sort((a, b) =>
      CHECK_ORDER[a.v.status] - CHECK_ORDER[b.v.status] ||
      (a.v.status === 'failed' ? SEVERITY_ORDER[a.v.severity] - SEVERITY_ORDER[b.v.severity] : 0) ||
      a.i - b.i,
    )
    .map((x) => x.v)
}

// What the checks said about a person's own value. It is information only: the field never becomes machine-verified.
export const VALIDATION_LINE = {
  passed: 'Your value passes the checks — still not machine-verified',
  failed: 'Your value fails the checks — still not machine-verified',
  not_checked: 'No check could test your value — still not machine-verified',
} as const
