import { describe, expect, it } from 'vitest'
import type { DocumentResult, FieldRecord } from '../types'
import { countFields, isReviewed, needsPerson, summaryCounts } from './fields'

const f = (over: Partial<FieldRecord>): FieldRecord => ({
  field: 'total',
  original_value: null,
  final_value: null,
  status: 'needs_review',
  ...over,
})
const review = { at: 't', decision: 'confirmed' as const, value: '1' }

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
    expect(countFields(fields)).toEqual({ verified: 1, recovered: 1, needsReview: 1, reviewed: 1 })
  })

  it('uses the document when it is known and the stored counts otherwise', () => {
    const summary = { id: 'a', filename: 'x', created_at: 't', verified: 3, recovered: 1, needs_review: 2 }
    expect(summaryCounts(summary)).toEqual({ verified: 3, recovered: 1, needsReview: 2, reviewed: 0 })
    const doc = { id: 'a', filename: 'x', rule_results: [], fields: [f({}), f({ field: 'd', review })] } as DocumentResult
    expect(summaryCounts(summary, doc)).toEqual({ verified: 0, recovered: 0, needsReview: 1, reviewed: 1 })
  })
})
