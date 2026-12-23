import { describe, expect, it } from 'vitest'
import { formatChange, formatDay, formatMoney, longMonth, shortMonth, ticks } from './money'

describe('formatMoney', () => {
  it.each([
    ['159000.00', 'INR', '₹1,59,000'], ['1234567.50', 'INR', '₹12,34,567.50'], ['-5000.00', 'INR', '-₹5,000'],
    ['1234567.5', 'USD', '$1,234,567.50'], ['0.00', 'INR', '₹0'],
  ])('%s %s', (amount, currency, shown) => expect(formatMoney(amount, currency)).toBe(shown))
})

it('names months and days without shifting them by the time zone', () => {
  expect([shortMonth('2026-04'), longMonth('2027-01'), formatDay('2026-03-31')]).toEqual(['Apr', 'January 2027', '31 Mar 2026'])
})

it('says which way a change went in words', () => {
  expect([formatChange('-42.3'), formatChange('412.5'), formatChange('0.0'), formatChange(null)]).toEqual(['down 42.3%', 'up 412.5%', 'no change', ''])
})

describe('ticks', () => {
  it.each([
    [0, 30000, [0, 10000, 20000, 30000]], [-1000, 3000, [-1000, 0, 1000, 2000, 3000]], [0, 0, [0]],
  ])('covers %s to %s through zero', (low, high, expected) => {
    const out = ticks(low, high)
    expect(out).toContain(0)
    expect(out[0]).toBeLessThanOrEqual(low)
    expect(out[out.length - 1]).toBeGreaterThanOrEqual(high)
    if (high) expect(out).toEqual(expected)
  })
})
