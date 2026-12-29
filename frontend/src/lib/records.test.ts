import { describe, expect, it } from 'vitest'
import type { DocumentSummary, Verdict } from '../apitypes'
import { row } from '../test-authenticity'
import { entriesOf, matches, NO_FILTERS, periodsOf } from './records'

const doc = (id: string, day: string): DocumentSummary => ({
  id, filename: `${id}.pdf`, created_at: `${day}T06:00:00Z`, verified: 0, healed: 0, filled: 0, not_recoverable: 0, processing: 'done',
})
const entry = (id: string, day: string, verdict: Verdict, changes = {}) => entriesOf([doc(id, day)], [row(id, verdict, changes)])[0]

describe('matches', () => {
  const e = entry('scan', '2026-12-10', 'suspicious', { number: 'INV-77', review: 'waiting' })
  it.each([
    [{}, true], [{ text: 'inv-7' }, true], [{ text: 'SCAN' }, true], [{ text: 'other' }, false],
    [{ verdict: 'suspicious' as const }, true], [{ verdict: 'likely_genuine' as const }, false],
    [{ review: 'waiting' as const }, true], [{ review: 'none' as const }, false],
    [{ from: '2026-12-10', to: '2026-12-10' }, true], [{ from: '2026-12-11' }, false], [{ to: '2026-12-09' }, false],
  ])('%o -> %s', (filters, expected) => expect(matches(e, { ...NO_FILTERS, ...filters })).toBe(expected))

  it('does not count a file without a result as one without a decision', () => {
    expect(matches(entriesOf([doc('a', '2026-12-10')], [])[0], { ...NO_FILTERS, review: 'none' })).toBe(false)
  })
})

describe('periodsOf', () => {
  it('counts per day, keeps empty days, and leaves out files without a result', () => {
    const { unit, periods } = periodsOf([entry('a', '2026-12-10', 'suspicious'), entry('b', '2026-12-12', 'likely_genuine'), entry('c', '2026-12-12', 'potentially_forged'), entriesOf([doc('d', '2026-12-20')], [])[0]])
    expect(unit).toBe('day')
    expect(periods.map((p) => [p.start, p.flagged, p.other])).toEqual([['2026-12-10', 1, 0], ['2026-12-11', 0, 0], ['2026-12-12', 1, 1]])
  })
  it('goes over to weeks and months, and loses nothing', () => {
    const weeks = periodsOf([entry('a', '2026-11-02', 'suspicious'), entry('b', '2026-12-12', 'unverified')])
    expect(weeks.unit).toBe('week')
    expect(weeks.periods).toHaveLength(6)
    const months = periodsOf([entry('a', '2026-01-31', 'suspicious'), entry('b', '2026-12-12', 'unverified')])
    expect(months.unit).toBe('month')
    expect(months.periods).toHaveLength(12)
    expect(months.periods.reduce((n, p) => n + p.flagged + p.other, 0)).toBe(2)
  })
  it('has nothing to draw without results', () => expect(periodsOf([]).periods).toEqual([]))
})
