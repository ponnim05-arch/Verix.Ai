import type { DocumentSummary } from '../apitypes'
import type { DocumentResult, FieldRecord, Kind, RecoveryEvent, Summary, Validation } from '../types'

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: 'Invoice number',
  date: 'Date',
  vendor_name: 'Vendor',
  vendor_address: 'Vendor address',
  vendor_phone: 'Vendor phone',
  vendor_email: 'Vendor email',
  gstin: 'GSTIN',
  customer_name: 'Customer',
  subtotal: 'Subtotal',
  discount: 'Discount',
  shipping: 'Shipping',
  tax_rate: 'Tax rate',
  tax: 'GST',
  total: 'Total',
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
  text_layer: 'Text layer read',
  constrained: 'Constrained re-read',
  derive: 'Calculated',
  history: 'Filled from history',
}

// A method key the server may add later still shows as itself rather than as "undefined".
export const methodLabel = (method: string): string => (METHOD_LABELS as Record<string, string>)[method] ?? method

// The same methods named as ATTEMPTS: an attempt may fail or be skipped, so a lookup is never called a fill and a
// calculation is not called a result. METHOD_LABELS name the method behind a value that was accepted.
const ATTEMPT_LABELS: Partial<Record<Method, string>> = { derive: 'Calculation', history: 'History lookup' }
export const attemptLabel = (method: string): string => (ATTEMPT_LABELS as Record<string, string>)[method] ?? methodLabel(method)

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
  skipped: 'Skipped',
}

export const CHECK_LABELS: Record<Validation['status'], string> = {
  passed: 'Passed',
  failed: 'Failed',
  not_applicable: 'Not applicable',
}

// Why an attempt that did not succeed did not: from what the attempt itself recorded, never guessed beyond that.
export function whyNotWorked(e: Pick<RecoveryEvent, 'outcome' | 'recovered_value' | 'validation_result'>): string | null {
  if (e.outcome === 'recovered') return null
  if (e.outcome === 'skipped') return 'This method was not available or had already been tried.'
  if (e.recovered_value === null) return 'Nothing readable came out of this attempt.'
  if (e.validation_result === 'failed') return 'The new reading did not pass its check.'
  return 'The new reading could not be confirmed by any check.'
}

export const runLabel = (run: number) => (run === 0 ? 'Initial processing' : `Retry ${run}`)

export const VALIDATION_RESULT_LABELS: Record<RecoveryEvent['validation_result'], string> = {
  passed: 'Passed',
  failed: 'Did not pass',
  not_checked: 'Not checked',
}

// ---- field statuses ------------------------------------------------------------------------------------------------
// One place decides how a field is named and coloured. Only the server's own status can make a field green: a field is
// "verified" when a rule or a confident reading stands behind it. A healed value was re-read and confirmed; a derived
// or history-filled value is shown as filled, never as verified.

export type StatusName = FieldRecord['status']
export type Tone = 'verified' | 'healed' | 'derived' | 'history' | 'unrecovered' | 'filled' | 'failed' | 'neutral'

export const STATUS_LABELS: Record<StatusName, string> = {
  verified: 'Verified',
  healed: 'Auto-healed',
  derived: 'Derived',
  from_history: 'Filled from history',
  not_recoverable: 'Not recoverable',
}

const STATUS_TONES: Record<StatusName, Tone> = {
  verified: 'verified',
  healed: 'healed',
  derived: 'derived',
  from_history: 'history',
  not_recoverable: 'unrecovered',
}

export const statusLabel = (f: Pick<FieldRecord, 'status'>): string => STATUS_LABELS[f.status]
export const statusTone = (f: Pick<FieldRecord, 'status'>): Tone => STATUS_TONES[f.status]

export interface Counts {
  verified: number
  healed: number
  filled: number // derived by calculation or filled from history
  notRecoverable: number
}

const NO_COUNTS: Counts = { verified: 0, healed: 0, filled: 0, notRecoverable: 0 }

export function countFields(fields: FieldRecord[]): Counts {
  const counts = { ...NO_COUNTS }
  for (const f of fields) {
    switch (f.status) {
      case 'verified': counts.verified += 1; break
      case 'healed': counts.healed += 1; break
      case 'not_recoverable': counts.notRecoverable += 1; break
      default: counts.filled += 1
    }
  }
  return counts
}

// The stored totals of a library row or of the whole library.
export const summaryCounts = (s: Pick<DocumentSummary, 'verified' | 'healed' | 'filled' | 'not_recoverable'>): Counts => ({
  verified: s.verified,
  healed: s.healed,
  filled: s.filled,
  notRecoverable: s.not_recoverable,
})

// The document's own summary when the server sent one; otherwise it is counted from the fields.
export function documentSummary(doc: DocumentResult): Summary {
  if (doc.summary) return doc.summary
  const count = (status: StatusName) => doc.fields.filter((f) => f.status === status).length
  return {
    fields: doc.fields.length,
    verified: count('verified'),
    healed: count('healed'),
    derived: count('derived'),
    from_history: count('from_history'),
    not_recoverable: count('not_recoverable'),
    validations_failed: (doc.validations ?? []).filter((v) => v.status === 'failed').length,
    attempts: (doc.recovery_events ?? []).length,
  }
}

export type Outcome = NonNullable<DocumentResult['outcome']>
const OUTCOMES: Record<Outcome, { label: string; tone: Tone }> = {
  processing: { label: 'Processing', tone: 'neutral' },
  complete: { label: 'Complete', tone: 'healed' },
  partial: { label: 'Partial', tone: 'unrecovered' },
  failed: { label: 'Failed', tone: 'failed' },
}

export const outcomeInfo = (outcome: Outcome) => ({ outcome, ...OUTCOMES[outcome] })

export function documentOutcome(doc: DocumentResult): { outcome: Outcome; label: string; tone: Tone } {
  if (doc.outcome) return outcomeInfo(doc.outcome)
  if (doc.processing === 'queued' || doc.processing === 'running') return outcomeInfo('processing')
  if (doc.processing === 'failed' || doc.fields.length === 0) return outcomeInfo('failed')
  return outcomeInfo(doc.fields.some((f) => f.status === 'not_recoverable') ? 'partial' : 'complete')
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

// The agent writes its steps with ASCII arrows; the page shows real ones.
export const stepText = (message: string): string => message.replaceAll(' -> ', ' → ')

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

export function ribbonText(counts: Partial<Counts>): string {
  const c = { ...NO_COUNTS, ...counts }
  if (c.verified + c.healed + c.filled + c.notRecoverable === 0) return 'No fields read'
  return `${c.verified} verified, ${c.healed} auto-healed, ${c.filled} filled, ${c.notRecoverable} not recoverable`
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
  export: 'Export',
}

// The fields that caused a failed check. An older payload has no failing_fields: then every listed field counts.
export function failingFields(v: Validation): string[] {
  if (v.status !== 'failed') return []
  return v.failing_fields && v.failing_fields.length > 0 ? v.failing_fields : v.fields
}

const CHECK_ORDER: Record<Validation['status'], number> = { failed: 0, passed: 1, not_applicable: 2 }
const SEVERITY_ORDER: Record<Validation['severity'], number> = { error: 0, warning: 1, info: 2 }

// Failed checks first (errors before warnings), then passed, then the ones that do not apply. Stable inside each group.
export function sortValidations(validations: Validation[]): Validation[] {
  return validations
    .map((v, i) => ({ v, i }))
    .sort((a, b) =>
      CHECK_ORDER[a.v.status] - CHECK_ORDER[b.v.status] ||
      (a.v.status === 'failed' ? SEVERITY_ORDER[a.v.severity] - SEVERITY_ORDER[b.v.severity] : 0) ||
      a.i - b.i,
    )
    .map((x) => x.v)
}
