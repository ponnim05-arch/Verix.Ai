import type { DocumentSummary, ReviewStatus, Verdict, VerdictSummary } from '../apitypes'

// One checked (or still unread) invoice as the dashboard and the history show it.
export interface Entry {
  id: string
  filename: string
  created_at: string
  processing: DocumentSummary['processing']
  result: VerdictSummary | null
}

export const entriesOf = (summaries: DocumentSummary[], results: VerdictSummary[]): Entry[] => {
  const known = new Map(results.map((r) => [r.id, r]))
  return summaries
    .map((s) => ({ id: s.id, filename: s.filename, created_at: s.created_at, processing: s.processing, result: known.get(s.id) ?? null }))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
}

export interface Filters { text: string; verdict: Verdict | 'all'; review: ReviewStatus | 'all'; from: string; to: string }
export const NO_FILTERS: Filters = { text: '', verdict: 'all', review: 'all', from: '', to: '' }
export const isFiltered = (f: Filters) => f.text.trim() !== '' || f.verdict !== 'all' || f.review !== 'all' || f.from !== '' || f.to !== ''

// The day on this computer, as the date fields give it: 2026-12-29.
export const dayOf = (when: string | Date): string => {
  const d = new Date(when)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function matches(e: Entry, f: Filters): boolean {
  const words = f.text.trim().toLowerCase()
  const day = dayOf(e.created_at)
  return (
    (!words || e.filename.toLowerCase().includes(words) || (e.result?.number ?? '').toLowerCase().includes(words))
    && (f.verdict === 'all' || e.result?.verdict === f.verdict)
    && (f.review === 'all' || (e.result !== null && e.result.review === f.review))
    && (!f.from || day >= f.from) && (!f.to || day <= f.to)
  )
}

export const FLAGGED: Verdict[] = ['potentially_forged', 'ai_generated', 'suspicious']

export interface Period { start: string; label: string; flagged: number; other: number }

const shortDay = (d: Date) => d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

// Checked invoices per day (up to two weeks), week or month, from the first to the last one, empty periods included.
export function periodsOf(entries: Entry[]): { unit: 'day' | 'week' | 'month'; periods: Period[] } {
  const checked = entries.filter((e) => e.result)
  if (checked.length === 0) return { unit: 'day', periods: [] }
  const days = checked.map((e) => new Date(`${dayOf(e.created_at)}T00:00:00`)).sort((a, b) => a.getTime() - b.getTime())
  const span = Math.round((days[days.length - 1].getTime() - days[0].getTime()) / 86_400_000) + 1
  const unit = span <= 14 ? 'day' : span <= 12 * 7 ? 'week' : 'month'
  const start = (d: Date) => {
    const s = new Date(d)
    if (unit === 'week') s.setDate(s.getDate() - ((s.getDay() + 6) % 7)) // weeks start on Monday
    if (unit === 'month') s.setDate(1)
    return s
  }
  const next = (d: Date) => {
    const n = new Date(d)
    if (unit === 'month') n.setMonth(n.getMonth() + 1)
    else n.setDate(n.getDate() + (unit === 'week' ? 7 : 1))
    return n
  }
  const periods: Period[] = []
  for (let d = start(days[0]); d <= days[days.length - 1]; d = next(d)) {
    periods.push({ start: dayOf(d), label: unit === 'month' ? d.toLocaleDateString('en-GB', { month: 'short', year: '2-digit' }) : shortDay(d), flagged: 0, other: 0 })
  }
  for (const e of checked) {
    const p = periods.find((x) => x.start === dayOf(start(new Date(`${dayOf(e.created_at)}T00:00:00`))))
    if (p) p[FLAGGED.includes(e.result!.verdict) ? 'flagged' : 'other'] += 1
  }
  return { unit, periods }
}
