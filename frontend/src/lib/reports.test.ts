import { describe, expect, it } from 'vitest'
import type { DocumentSummary, Stats } from '../apitypes'
import { librarySummary } from './reports'

const sum = (id: string, verified: number, healed: number, filled: number, not_recoverable: number, processing: DocumentSummary['processing'] = 'done'): DocumentSummary => ({
  id, filename: `${id}.png`, created_at: 't', verified, healed, filled, not_recoverable, processing,
})
const stats = (documents: number, verified: number, healed: number, filled: number, not_recoverable: number): Stats => ({ documents, verified, healed, filled, not_recoverable })

describe('librarySummary', () => {
  it('has no outcome for an empty library', () => {
    const s = librarySummary(stats(0, 0, 0, 0, 0), [])
    expect(s.outcome).toBeNull()
    expect(s.documents).toEqual({ total: 0, withOpen: 0 })
  })

  it('is complete when nothing is unrecovered, partial when anything is, processing while a document is queued', () => {
    expect(librarySummary(stats(1, 5, 0, 0, 0), [sum('a', 5, 0, 0, 0)]).outcome?.label).toBe('Complete')
    expect(librarySummary(stats(1, 4, 1, 1, 0), [sum('a', 4, 1, 1, 0)]).outcome?.label).toBe('Complete')
    expect(librarySummary(stats(1, 4, 0, 0, 1), [sum('a', 4, 0, 0, 1)]).outcome?.label).toBe('Partial')
    expect(librarySummary(stats(1, 0, 0, 0, 3), [sum('a', 0, 0, 0, 3, 'queued')]).outcome?.label).toBe('Processing')
  })

  it('counts documents with an unrecovered field and carries the stored field counts', () => {
    const s = librarySummary(stats(2, 6, 1, 2, 3), [sum('a', 2, 1, 2, 3), sum('b', 4, 0, 0, 0)])
    expect(s.documents).toEqual({ total: 2, withOpen: 1 })
    expect(s.fields).toEqual({ verified: 6, healed: 1, filled: 2, notRecoverable: 3 })
  })
})
