import { describe, expect, it } from 'vitest'
import type { DocumentResult, FieldRecord } from '../types'
import {
  countFields, documentOutcome, documentSummary, methodLabel, ribbonText, statusLabel, statusTone, summaryCounts, timelineClass,
} from './fields'

const f = (over: Partial<FieldRecord>): FieldRecord => ({
  field: 'total',
  original_value: null,
  final_value: null,
  status: 'not_recoverable',
  ...over,
})
const ZERO = { verified: 0, healed: 0, filled: 0, notRecoverable: 0 }

describe('counts', () => {
  it('counts derived and history-filled fields together as filled', () => {
    const fields = [
      f({ field: 'a', status: 'verified' }),
      f({ field: 'b', status: 'healed' }),
      f({ field: 'c', status: 'derived' }),
      f({ field: 'd', status: 'from_history' }),
      f({ field: 'e' }),
    ]
    expect(countFields(fields)).toEqual({ verified: 1, healed: 1, filled: 2, notRecoverable: 1 })
  })

  it('reads a stored summary row', () => {
    const summary = { verified: 3, healed: 1, filled: 2, not_recoverable: 1 }
    expect(summaryCounts(summary)).toEqual({ verified: 3, healed: 1, filled: 2, notRecoverable: 1 })
  })
})

describe('timelineClass', () => {
  it('colours a rule event by its outcome, never green for a failure', () => {
    expect(timelineClass({ kind: 'rule', message: 'Totals check passed: ok' })).toBe('tl-rule tl-rule-passed')
    expect(timelineClass({ kind: 'rule', message: 'Totals check failed: expected 1 but read 2' })).toBe('tl-rule tl-rule-failed')
    expect(timelineClass({ kind: 'rule', message: 'Verification finished: 0 verified, 0 auto-healed, 0 filled, 7 not recoverable' })).toBe('tl-rule')
  })
  it('leaves other kinds alone', () => {
    expect(timelineClass({ kind: 'upload', message: 'x failed: y' })).toBe('tl-upload')
  })
})

describe('status labels', () => {
  const cases: [FieldRecord['status'], string, string][] = [
    ['verified', 'Verified', 'verified'],
    ['healed', 'Auto-healed', 'healed'],
    ['derived', 'Derived (calculated)', 'filled'],
    ['from_history', 'Filled from history', 'filled'],
    ['not_recoverable', 'Not recoverable', 'failed'],
  ]
  it.each(cases)('maps %s to %s', (status, label, tone) => {
    expect(statusLabel(f({ status }))).toBe(label)
    expect(statusTone(f({ status }))).toBe(tone)
  })

  it('never gives a filled or unrecovered field the verified tone', () => {
    for (const status of ['derived', 'from_history', 'not_recoverable'] as const) {
      expect(statusTone(f({ status }))).not.toBe('verified')
    }
  })
})

describe('ribbon text', () => {
  it('names every count', () => {
    expect(ribbonText({ verified: 1, healed: 2, filled: 3, notRecoverable: 4 })).toBe('1 verified, 2 auto-healed, 3 filled, 4 not recoverable')
  })
  it('says so when there are no fields', () => {
    expect(ribbonText(ZERO)).toBe('No fields read')
    expect(ribbonText({})).toBe('No fields read')
  })
})

describe('document summary and outcome', () => {
  const base = { id: 'a', filename: 'x', rule_results: [] }
  it('uses the server summary and outcome when present', () => {
    const summary = { fields: 7, verified: 4, healed: 1, derived: 1, from_history: 0, not_recoverable: 1, validations_failed: 2, attempts: 3 }
    const doc = { ...base, fields: [], summary, outcome: 'partial' } as DocumentResult
    expect(documentSummary(doc)).toEqual(summary)
    expect(documentOutcome(doc)).toEqual({ outcome: 'partial', label: 'Partial', tone: 'filled' })
  })
  it('derives both from the fields when the server sent none', () => {
    const doc = { ...base, fields: [f({ status: 'verified' }), f({ field: 'b', status: 'healed' })] } as DocumentResult
    expect(documentSummary(doc)).toMatchObject({ fields: 2, verified: 1, healed: 1, derived: 0, from_history: 0, not_recoverable: 0, validations_failed: 0, attempts: 0 })
    expect(documentOutcome(doc).outcome).toBe('complete')
    expect(documentOutcome({ ...doc, fields: [f({})] } as DocumentResult).outcome).toBe('partial')
    expect(documentOutcome({ ...doc, processing: 'running' } as DocumentResult).outcome).toBe('processing')
    expect(documentOutcome({ ...doc, processing: 'failed' } as DocumentResult).outcome).toBe('failed')
  })
})

describe('method labels', () => {
  it('names every method and falls back to the raw key', () => {
    expect(methodLabel('text_layer')).toBe('Text layer read')
    expect(methodLabel('derive')).toBe('Calculated')
    expect(methodLabel('preprocess_contrast')).toBe('Contrast boost')
    expect(methodLabel('something_new')).toBe('something_new')
  })
})
