import { describe, expect, it } from 'vitest'
import type { DocumentSummary, Stats } from '../apitypes'
import type { DocumentResult, FieldRecord } from '../types'
import { librarySummary } from './reports'

const f = (field: string, status: FieldRecord['status'], extra: Partial<FieldRecord> = {}): FieldRecord => ({ field, original_value: 'x', final_value: status === 'needs_review' ? null : 'x', status, ...extra })
const doc = (id: string, fields: FieldRecord[]): DocumentResult => ({ id, filename: `${id}.png`, rule_results: [], fields })
const sum = (id: string, verified: number, recovered: number, needs_review: number): DocumentSummary => ({ id, filename: `${id}.png`, created_at: 't', verified, recovered, needs_review })
const stats = (documents: number, verified: number, recovered: number, needs_review: number): Stats => ({ documents, verified, recovered, needs_review })

describe('librarySummary', () => {
  it('has no outcome for an empty library', () => {
    const s = librarySummary(stats(0, 0, 0, 0), [], [], false)
    expect(s.outcome).toBeNull()
    expect(s.documents).toEqual({ total: 0, withOpen: 0 })
  })

  it('is verified when everything is, recovered when something was recovered, needs review when anything is open', () => {
    expect(librarySummary(stats(1, 5, 0, 0), [sum('a', 5, 0, 0)], [], false).outcome?.label).toBe('Verified')
    expect(librarySummary(stats(1, 4, 1, 0), [sum('a', 4, 1, 0)], [], false).outcome?.label).toBe('Recovered')
    expect(librarySummary(stats(1, 4, 0, 1), [sum('a', 4, 0, 1)], [doc('a', [f('total', 'needs_review')])], false).outcome?.label).toBe('Needs Human Review')
  })

  it('splits the open fields by state from the documents that hold them, and counts documents with open fields', () => {
    const sugg = { at: 't', basis: 'b', method: 'arithmetic' as const, validation: 'not_checked' as const, value: '1' }
    const open = doc('a', [
      f('total', 'needs_review'),
      f('tax', 'needs_review', { suggestion: sugg }),
      f('date', 'needs_review', { review: { at: 't', decision: 'corrected', value: 'v' } }),
      f('gstin', 'needs_review', { review: { at: 't', decision: 'rejected', value: 'v' } }),
    ])
    const s = librarySummary(stats(2, 6, 1, 4), [sum('a', 2, 1, 4), sum('b', 4, 0, 0)], [open], false)
    expect(s.documents).toEqual({ total: 2, withOpen: 1 })
    expect(s.fields).toMatchObject({ verified: 6, recovered: 1, pending: 1, needsReview: 1, reviewed: 1, rejected: 1, notProcessed: 0 })
  })

  it('omits the breakdown rather than guess when more documents are open than were loaded or a document failed to load', () => {
    const open = doc('a', [f('total', 'needs_review')])
    expect(librarySummary(stats(60, 0, 0, 60), [], [open], true).fields).toBeNull()
    expect(librarySummary(stats(2, 0, 0, 2), [sum('a', 0, 0, 1), sum('b', 0, 0, 1)], [open], false).fields).toBeNull()
  })
})
