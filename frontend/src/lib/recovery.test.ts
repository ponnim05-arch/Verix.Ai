import { describe, expect, it } from 'vitest'
import { ApiError } from '../api'
import type { RecoverResponse } from '../apitypes'
import type { DocumentResult, FieldRecord } from '../types'
import { canRetryField, recoverableFields, recoveryError, recoveryOutcome } from './recovery'

const field = (over: Partial<FieldRecord>): FieldRecord => ({ field: 'total', original_value: 'x', final_value: null, status: 'needs_review', source: { page: 1, bbox: [1, 2, 3, 4] }, ...over })
const doc = (fields: FieldRecord[], runs = 0): DocumentResult => ({ id: 'd', filename: 'f.png', rule_results: [], fields, recovery_runs: runs })

describe('recoverableFields', () => {
  it('lists unreviewed needs_review fields that have a source region', () => {
    const d = doc([
      field({ field: 'total' }),
      field({ field: 'tax', source: null }),
      field({ field: 'date', review: { at: 't', decision: 'confirmed', value: 'v' } }),
      field({ field: 'gstin', status: 'verified', final_value: 'g' }),
      field({ field: 'subtotal', suggestion: { at: 't', basis: 'b', method: 'arithmetic', validation: 'not_checked', value: '1' } }),
    ])
    expect(recoverableFields(d).map((f) => f.field)).toEqual(['total', 'subtotal'])
  })
})

describe('canRetryField', () => {
  it('is true only for fields a confirming rule (totals, date, GSTIN) can settle', () => {
    for (const name of ['subtotal', 'tax', 'total', 'date', 'gstin']) expect(canRetryField(field({ field: name })), name).toBe(true)
    for (const name of ['invoice_number', 'customer_name']) expect(canRetryField(field({ field: name })), name).toBe(false)
  })

  it('needs a source region and no review', () => {
    expect(canRetryField(field({ source: null }))).toBe(false)
    expect(canRetryField(field({ review: { at: 't', decision: 'rejected', value: 'v' } }))).toBe(false)
    expect(canRetryField(field({ status: 'verified', final_value: '1' }))).toBe(false)
  })

  it('keeps invoice number and customer name out of the whole-run list', () => {
    const d = doc([field({ field: 'invoice_number' }), field({ field: 'customer_name' }), field({ field: 'date' })])
    expect(recoverableFields(d).map((f) => f.field)).toEqual(['date'])
  })
})

describe('recoveryOutcome', () => {
  const before = doc([field({ field: 'total' }), field({ field: 'tax' })], 0)
  const response = (result: DocumentResult, recovered: string[], still: string[]): RecoverResponse => ({ result, recovered, still_needs_review: still })

  it('says everything recovered when no field is left for a person', () => {
    const after = doc([field({ field: 'total', status: 'recovered_verified', final_value: '1' }), field({ field: 'tax', status: 'verified', final_value: '2' })], 1)
    const o = recoveryOutcome(before, response(after, ['total', 'tax'], []))
    expect(o.kind).toBe('success')
    expect(o.message).toBe('Recovered Total, GST, verified by rule.')
  })

  it('reports a partial result with the server counts', () => {
    const after = doc([field({ field: 'total', status: 'recovered_verified', final_value: '1' }), field({ field: 'tax' })], 1)
    const o = recoveryOutcome(before, response(after, ['total'], ['tax']))
    expect(o.kind).toBe('partial')
    expect(o.message).toBe('Recovered Total; 1 still needs review.')
  })

  it('does not count a field you already reviewed as still needing review', () => {
    const reviewed = field({ field: 'tax', review: { at: 't', decision: 'confirmed', value: 'v' } })
    const after = doc([field({ field: 'total', status: 'recovered_verified', final_value: '1' }), reviewed], 1)
    const o = recoveryOutcome(before, response(after, ['total'], ['tax']))
    expect(o.kind).toBe('success')
  })

  it('says nothing could be recovered and that the originals are kept', () => {
    const after = doc([field({ field: 'total' }), field({ field: 'tax' })], 1)
    const o = recoveryOutcome(before, response(after, [], ['total', 'tax']))
    expect(o.kind).toBe('none')
    expect(o.message).toBe('Nothing could be recovered — the original values are kept and sent to human review.')
  })

  it('mentions new machine suggestions, and that no run was used when none ran', () => {
    const sug = { at: 't', basis: 'b', method: 'format_correction' as const, validation: 'passed' as const, value: 'S' }
    const after = doc([field({ field: 'total', suggestion: sug }), field({ field: 'tax' })], 1)
    expect(recoveryOutcome(before, response(after, [], ['total', 'tax'])).message).toMatch(/1 new machine suggestion/)
    const ranNone = recoveryOutcome(before, response(before, [], ['total', 'tax']))
    expect(ranNone.message).toMatch(/No recovery run was used/)
  })
})

describe('recoveryError', () => {
  it('keeps the server sentence for the known statuses', () => {
    expect(recoveryError(new ApiError('This document has reached its recovery limit.', 409))).toBe('This document has reached its recovery limit. The original values are unchanged.')
    expect(recoveryError(new ApiError('A recovery is already running for this document.', 409))).toMatch(/already running/)
    expect(recoveryError(new ApiError('The server is busy. Try again in a moment.', 429))).toMatch(/busy/)
    expect(recoveryError(new ApiError('Text recognition is unavailable on the server.', 503))).toMatch(/unavailable/)
  })
  it('explains a network failure and an unknown error without claiming success', () => {
    expect(recoveryError(new ApiError('Could not reach the server. Check your connection and try again.', 0))).toMatch(/Could not reach the server/)
    expect(recoveryError(new Error('boom'))).toBe('Recovery failed. The original values are unchanged.')
    expect(recoveryError('weird')).toBe('Recovery failed. The original values are unchanged.')
  })
})
