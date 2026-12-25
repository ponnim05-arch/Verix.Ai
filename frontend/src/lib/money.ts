// Amounts arrive as decimal text. They are only turned into numbers to be shown.
export function formatMoney(amount: string, currency: string): string {
  return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-US', {
    style: 'currency', currency, currencyDisplay: 'narrowSymbol', trailingZeroDisplay: 'stripIfInteger',
  }).format(Number(amount))
}

// "Profit ₹500", "Loss ₹500" or "₹0": the word carries the sign.
export function profitText(amount: string, currency: string): string {
  const word = Number(amount) < 0 ? 'Loss ' : Number(amount) > 0 ? 'Profit ' : ''
  return word + formatMoney(amount.replace('-', ''), currency)
}

const month = (iso: string, style: 'short' | 'long') =>
  new Date(Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, 1)).toLocaleDateString('en-US', { month: style, timeZone: 'UTC' })

export const shortMonth = (iso: string) => month(iso, 'short')
export const longMonth = (iso: string) => `${month(iso, 'long')} ${iso.slice(0, 4)}`

export const formatDay = (iso: string) => `${Number(iso.slice(8, 10))} ${shortMonth(iso)} ${iso.slice(0, 4)}`

export function formatChange(percent: string | null): string {
  if (percent === null) return ''
  const n = Number(percent)
  if (n === 0) return 'no change'
  return `${n > 0 ? 'up' : 'down'} ${Math.abs(n).toLocaleString('en-IN')}%`
}

// Round tick values from at or below `low` to at or above `high`, always through zero.
export function ticks(low: number, high: number): number[] {
  const span = Math.max(high, 0) - Math.min(low, 0) || 1
  const rough = span / 4
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= rough) ?? 10 * power
  const out: number[] = []
  for (let i = Math.floor(Math.min(low, 0) / step); i <= Math.ceil(Math.max(high, 0) / step); i++) out.push(i * step)
  return out
}
