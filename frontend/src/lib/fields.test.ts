import { describe, expect, it } from 'vitest'
import type { DocumentResult, FieldRecord } from '../types'
import {
  countFields, documentOutcome, documentSummary, fieldState, isReviewed, methodLabel, needsPerson, ribbonText,
  stateLabel, stateTone, summaryCounts, timelineClass,
} from './fields'

const f = (over: Partial<FieldRecord>): FieldRecord => ({
  field: 'total',
  original_value: null,
  final_value: null,
  status: 'needs_review',
  ...over,
})
const review = { at: 't', decision: 'confirmed' as const, value: '1' }
const ZERO = { verified: 0, recovered: 0, pending: 0, needsReview: 0, reviewed: 0, rejected: 0, notProcessed: 0 }
const suggestion = { value: '27AAPFU0939F1ZV', method: 'format_correction' as const, validation: 'passed' as const, basis: 'O to 0', at: 't' }

describe('field helpers', () => {
  it('treats a reviewed needs_review field as reviewed, never as verified', () => {
    expect(isReviewed(f({ review }))).toBe(true)
    expect(isReviewed(f({}))).toBe(false)
    expect(isReviewed(f({ status: 'verified', final_value: '1' }))).toBe(false)
  })

  it('needs a person only when unverified and not reviewed', () => {
    expect(needsPerson(f({}))).toBe(true)
    expect(needsPerson(f({ review }))).toBe(false)
    expect(needsPerson(f({ status: 'verified' }))).toBe(false)
  })

  it('counts a document with reviewed fields kept apart from unreviewed ones', () => {
    const fields = [
      f({ field: 'a', status: 'verified' }),
      f({ field: 'b', status: 'recovered_verified' }),
      f({ field: 'c' }),
      f({ field: 'd', review }),
    ]
    expect(countFields(fields)).toEqual({ ...ZERO, verified: 1, recovered: 1, needsReview: 1, reviewed: 1 })
  })

  it('uses the document when it is known and the stored counts otherwise', () => {
    const summary = { id: 'a', filename: 'x', created_at: 't', verified: 3, recovered: 1, needs_review: 2 }
    expect(summaryCounts(summary)).toEqual({ ...ZERO, verified: 3, recovered: 1, needsReview: 2 })
    const doc = { id: 'a', filename: 'x', rule_results: [], fields: [f({}), f({ field: 'd', review })] } as DocumentResult
    expect(summaryCounts(summary, doc)).toEqual({ ...ZERO, needsReview: 1, reviewed: 1 })
  })
})

describe('timelineClass', () => {
  it('colours a rule event by its outcome, never green for a failure', () => {
    expect(timelineClass({ kind: 'rule', message: 'Totals check passed: ok' })).toBe('tl-rule tl-rule-passed')
    expect(timelineClass({ kind: 'rule', message: 'Totals check failed: expected 1 but read 2' })).toBe('tl-rule tl-rule-failed')
    expect(timelineClass({ kind: 'rule', message: 'Verification finished: 0 verified, 0 recovered, 7 needs review' })).toBe('tl-rule')
  })
  it('leaves other kinds alone', () => {
    expect(timelineClass({ kind: 'upload', message: 'x failed: y' })).toBe('tl-upload')
  })
})

describe('state labels', () => {
  const cases: [Partial<FieldRecord>, string, string][] = [
    [{ status: 'verified', state: 'verified' }, 'Verified', 'verified'],
    [{ status: 'recovered_verified', state: 'recovered' }, 'Recovered — verified by rule', 'recovered'],
    [{ state: 'pending_verification', suggestion }, 'Recovered — Pending Verification', 'pending'],
    [{ state: 'needs_review' }, 'Needs Human Review', 'review'],
    [{ state: 'human_reviewed', review }, 'Reviewed by you', 'reviewed'],
    [{ state: 'rejected', review: { ...review, decision: 'rejected' as const } }, 'Rejected', 'rejected'],
    [{ state: 'not_processed' }, 'Not Processed', 'neutral'],
  ]
  it.each(cases)('maps %o to %s', (over, label, tone) => {
    expect(stateLabel(f(over))).toBe(label)
    expect(stateTone(f(over))).toBe(tone)
  })

  it('derives the state from status, review and suggestion when the server sent none', () => {
    expect(fieldState(f({ status: 'verified' }))).toBe('verified')
    expect(fieldState(f({ status: 'recovered_verified' }))).toBe('recovered')
    expect(fieldState(f({ review }))).toBe('human_reviewed')
    expect(fieldState(f({ review: { ...review, decision: 'rejected' } }))).toBe('rejected')
    expect(fieldState(f({ suggestion }))).toBe('pending_verification')
    expect(fieldState(f({}))).toBe('needs_review')
  })

  it('never turns a field green unless the server status says it is verified', () => {
    expect(fieldState(f({ status: 'needs_review', state: 'verified' }))).toBe('needs_review')
    expect(fieldState(f({ status: 'needs_review', state: 'recovered', review }))).toBe('human_reviewed')
    expect(stateTone(f({ status: 'needs_review', state: 'recovered' }))).toBe('review')
    expect(fieldState(f({ status: 'verified', state: 'needs_review' }))).toBe('verified')
  })
})

describe('counts with the new states', () => {
  it('counts pending, rejected and not processed apart, and keeps the old keys', () => {
    const fields = [
      f({ field: 'a', status: 'verified', state: 'verified' }),
      f({ field: 'b', state: 'pending_verification', suggestion }),
      f({ field: 'c', state: 'rejected', review: { ...review, decision: 'rejected' } }),
      f({ field: 'd', state: 'not_processed' }),
      f({ field: 'e', state: 'needs_review' }),
    ]
    expect(countFields(fields)).toEqual({ ...ZERO, verified: 1, pending: 1, rejected: 1, notProcessed: 1, needsReview: 1 })
  })

  it('words the extra counts only when they are not zero', () => {
    expect(ribbonText({ ...ZERO, verified: 1, needsReview: 1 })).toBe('1 verified, 0 recovered, 1 needs review')
    expect(ribbonText({ ...ZERO, verified: 1, pending: 2, rejected: 1, notProcessed: 3 })).toBe(
      '1 verified, 0 recovered, 2 pending verification, 0 need review, 1 rejected, 3 not processed',
    )
    expect(ribbonText({ ...ZERO, pending: 1 })).toBe('0 verified, 0 recovered, 1 pending verification, 0 need review')
  })
})

describe('document summary and outcome', () => {
  const base = { id: 'a', filename: 'x', rule_results: [] }
  it('uses the server summary and outcome when present', () => {
    const summary = { fields: 7, verified: 5, recovered: 1, pending_verification: 0, needs_review: 1, human_reviewed: 0, rejected: 0, not_processed: 0, validations_failed: 2, recovery_attempts: 3 }
    const doc = { ...base, fields: [], summary, outcome: 'needs_review' } as DocumentResult
    expect(documentSummary(doc)).toEqual(summary)
    expect(documentOutcome(doc)).toEqual({ outcome: 'needs_review', label: 'Needs Human Review', tone: 'review' })
  })
  it('derives both from the fields for an older document', () => {
    const doc = { ...base, fields: [f({ status: 'verified' }), f({ field: 'b', status: 'recovered_verified' })] } as DocumentResult
    expect(documentSummary(doc)).toMatchObject({ fields: 2, verified: 1, recovered: 1, needs_review: 0, validations_failed: 0, recovery_attempts: 0 })
    expect(documentOutcome(doc).outcome).toBe('recovered')
    expect(documentOutcome({ ...doc, fields: [f({ status: 'verified' })] } as DocumentResult).outcome).toBe('verified')
    expect(documentOutcome({ ...doc, fields: [f({})] } as DocumentResult).outcome).toBe('needs_review')
  })
})

describe('method labels', () => {
  it('names every method, including the new recovery methods, and falls back to the raw key', () => {
    expect(methodLabel('format_correction')).toBe('Format correction')
    expect(methodLabel('arithmetic')).toBe('Arithmetic check')
    expect(methodLabel('preprocess_contrast')).toBe('Contrast boost')
    expect(methodLabel('something_new')).toBe('something_new')
  })
})
