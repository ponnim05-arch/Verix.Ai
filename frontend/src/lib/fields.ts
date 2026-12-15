import type { DocumentSummary } from '../apitypes'
import type { Attempt, DocumentResult, FieldRecord, Kind } from '../types'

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

export const METHOD_LABELS: Record<Attempt['method'], string> = {
  ocr: 'OCR read',
  enhance_reocr: 'Enhanced re-read',
  alt_ocr: 'Enlarged re-read',
  vision_model: 'Vision model',
  preprocess_contrast: 'Contrast boost',
  preprocess_deskew: 'Deskew',
  preprocess_binarize: 'Black-and-white re-read',
}

export interface Counts {
  verified: number
  recovered: number
  needsReview: number // still waiting for a person
  reviewed: number // a person looked; still not machine-verified
}

// A human review never changes the status: reviewed fields stay needs_review on the server.
export const isReviewed = (f: FieldRecord) => f.status === 'needs_review' && !!f.review
export const needsPerson = (f: FieldRecord) => f.status === 'needs_review' && !f.review

export function countFields(fields: FieldRecord[]): Counts {
  const counts: Counts = { verified: 0, recovered: 0, needsReview: 0, reviewed: 0 }
  for (const f of fields) {
    if (f.status === 'verified') counts.verified += 1
    else if (f.status === 'recovered_verified') counts.recovered += 1
    else if (f.review) counts.reviewed += 1
    else counts.needsReview += 1
  }
  return counts
}

// The stored counts do not know about reviews; a fetched document does.
export function summaryCounts(summary: DocumentSummary, doc?: DocumentResult): Counts {
  if (doc) return countFields(doc.fields)
  return { verified: summary.verified, recovered: summary.recovered, needsReview: summary.needs_review, reviewed: 0 }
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

export function ribbonText({ verified, recovered, needsReview, reviewed }: Counts): string {
  if (verified + recovered + needsReview + reviewed === 0) return 'No fields read'
  const parts = [`${verified} verified`, `${recovered} recovered`, `${needsReview} ${needsReview === 1 ? 'needs' : 'need'} review`]
  if (reviewed > 0) parts.push(`${reviewed} reviewed by you`)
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
