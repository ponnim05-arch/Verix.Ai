import { describe, expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { finding, report } from '../test-authenticity'
import { detailsOf, nextSteps, rowsOf } from './plain'
import type { Row } from './plain'

const row = (rows: Row[], name: string) => rows.find((r) => r.name === name)

describe('rowsOf', () => {
  it('ticks what passed', () => {
    const rows = rowsOf(report({ qr: 'not_applicable', pdf_signature: 'not_applicable' }))
    expect(row(rows, 'Signs of editing')).toMatchObject({ mood: 'ok', text: 'None found' })
    expect(row(rows, 'Invoice totals')).toMatchObject({ mood: 'ok', text: 'The amounts add up' })
    expect(row(rows, 'QR code')).toMatchObject({ mood: 'unknown', text: 'No QR code on this invoice' })
    expect(row(rows, 'Digital signature')).toBeUndefined()
  })

  it.each(['not_run', 'not_applicable'] as const)('never ticks a check that is %s', (status) => {
    const all = Object.fromEntries(report().checks.map((c) => [c.id, status]))
    for (const r of rowsOf(report(all))) expect(r.mood).toBe('unknown')
  })

  it.each(['pdf_history', 'pdf_overlay', 'pdf_annotations', 'pdf_fonts'])('does not say “none found” for a PDF when %s could not run', (id) => {
    expect(row(rowsOf(report({ [id]: 'not_run' })), 'Signs of editing')).toMatchObject({ mood: 'unknown', text: 'Could not be fully checked' })
  })

  it.each(['image', 'scanned_pdf'] as const)('gives a clean %s no tick, because it hides most edits', (kind) => {
    const r = report()
    expect(row(rowsOf({ ...r, file: { ...r.file, kind } }), 'Signs of editing')).toMatchObject({ mood: 'unknown', text: expect.stringContaining('can hide them') })
  })

  it('does not claim that a GST number is registered when no register was asked', () => {
    expect(row(rowsOf(report()), 'GST number')!.text).toMatch(/Not looked up in the GST register/)
  })

  it('puts what was found first, red only for strong evidence', () => {
    const rows = rowsOf(report({ pdf_overlay: 'flagged', words: 'flagged' }, {
      findings: [finding({ check: 'words', strength: 'moderate', title: 'The words differ' }), finding(), finding({ title: 'Another' })],
    }))
    expect(rows[0]).toEqual({ name: 'Signs of editing', mood: 'alarm', text: 'A printed value was covered (and 1 more)' })
    expect(rows[1]).toEqual({ name: 'Invoice totals', mood: 'caution', text: 'The words differ' })
  })

  it('does not raise an alarm for a finding that is only context', () => {
    expect(rowsOf(report({}, { findings: [finding({ check: 'duplicate', strength: 'info' })] })).every((r) => r.mood !== 'alarm' && r.mood !== 'caution')).toBe(true)
  })
})

it('advises against paying only when something was found, and asks for the original of a photo', () => {
  expect(nextSteps(report({}, { verdict: 'potentially_forged' }))[0]).toBe('Do not pay yet.')
  expect(nextSteps(report()).join()).not.toMatch(/do not pay/i)
  const r = report({}, { verdict: 'unverified' })
  expect(nextSteps(r).join()).not.toMatch(/original PDF/)
  expect(nextSteps({ ...r, file: { ...r.file, kind: 'image' } })[0]).toMatch(/original PDF/)
})

it('shows no value that was not read, and says where a filled one came from', () => {
  const field = (name: string, status: FieldRecord['status'], final: string | null, seen = '()', ocr = 0.9): FieldRecord => ({
    field: name, original_value: seen, final_value: final, status, confidence: { score: 0.5, level: 'low', signals: [{ name: 'ocr', value: ocr, note: '' }] },
  } as unknown as FieldRecord)
  const details = detailsOf([field('total', 'not_recoverable', null), field('tax', 'derived', '18.00'), field('vendor_name', 'from_history', 'Acme'), field('date', 'verified', '01/02/2026')])
  expect(details.map((d) => [d.name, d.state, d.value])).toEqual([
    ['Seller', 'read', 'Acme'], ['Invoice number', 'missing', null], ['Date', 'read', '01/02/2026'], ['GST', 'read', '18.00'], ['Total', 'unread', null]])
  expect(details[0].note).toMatch(/not read on this one/)
  expect(details[2].note).toBeUndefined()

  // a clear but unconfirmed reading is shown as unconfirmed; a faint one, or noise, is not shown
  const total = (seen: string, ocr: number) => detailsOf([field('total', 'not_recoverable', null, seen, ocr)])[4]
  expect(total('₹ 1,180.00', 0.9)).toMatchObject({ state: 'unsure', value: '₹ 1,180.00', note: expect.stringMatching(/Not confirmed/) })
  expect(total('1,180.00', 0.4)).toMatchObject({ state: 'unread', value: null })
  expect(total('Excl.6% GS] Ry', 0.9)).toMatchObject({ state: 'unread', value: null })
})
