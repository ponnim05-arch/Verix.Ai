import { expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { report } from '../test-authenticity'
import { detailsOf, moreDetailsOf, nextSteps } from './plain'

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

it('shows a further detail as a fact only when the server confirmed it', () => {
  const detail = { field: 'ifsc' as const, label: 'IFSC', original_value: 'SBIN0001234', note: 'why' }
  expect(moreDetailsOf([{ ...detail, value: 'SBIN0001234', status: 'confirmed' }, { ...detail, value: null, status: 'unsure' }]).map((d) => d.state)).toEqual(['read', 'unsure'])
  expect(moreDetailsOf(undefined)).toEqual([])
})
