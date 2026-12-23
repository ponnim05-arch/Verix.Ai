import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { BusinessEntry, BusinessReport, Figures, MonthFigures, ReportMonth } from '../apitypes'
import { BusinessPage } from './BusinessPage'

vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), getReport: vi.fn(), listEntries: vi.fn(), getInsights: vi.fn() }))

const figures = (net = '0.00', tax = '0.00', ids: string[] = []): Figures => ({ net, tax, total: net, count: ids.length, ids })
const side = (f: Figures, previous_month: string | null = null, last_year: string | null = null): MonthFigures => ({ ...f, change: { previous_month, last_year } })
const NAMES = ['04', '05', '06', '07', '08', '09', '10', '11', '12'].map((m) => `2026-${m}`).concat('2027-01', '2027-02', '2027-03')

function report(over: Partial<BusinessReport> = {}): BusinessReport {
  const months = NAMES.map((month): ReportMonth => ({
    month, state: month < '2026-12' ? 'past' : month === '2026-12' ? 'current' : 'future', sales: side(figures()), purchases: side(figures()), difference: '0.00',
  }))
  months[6] = { ...months[6], sales: side(figures('26000.00', '4680.00', ['a'])), difference: '26000.00' }
  months[7] = {
    ...months[7], sales: side(figures('15000.00', '2700.00', ['b', 'c']), '-42.3', '50.0'), purchases: side(figures('11500.00', '500.00', ['d'])), difference: '3500.00',
  }
  return {
    business: 'Asha Traders', currency: 'INR', year: 2026, label: '2026-27', years: [2026, 2025], months,
    totals: { label: '2026-27', sales: figures('159000.00', '26095.00', ['a', 'b', 'c']), purchases: figures('61500.00', '3000.00', ['d']), difference: '97500.00', tax_difference: '23095.00' },
    previous_year: { label: '2025-26', sales: figures('14000.00', '2000.00', ['z']), purchases: figures('6000.00'), difference: '8000.00', tax_difference: '0.00' },
    left_out: [{ id: 'x', filename: 'x4.png', section: 'sale', reason: 'The invoice date could not be read' }],
    warnings: [{ id: 'w', filename: 'w1.png', section: 'sale', warning: 'The buyer on this invoice is you. Is it a purchase?' }], ...over,
  }
}
const entry = (id: string, party: string, over: Partial<BusinessEntry> = {}): BusinessEntry => ({
  id, filename: `${id}.png`, created_at: '', processing: 'done', section: 'sale', kind: 'invoice', currency: 'INR', number: null, date: '2026-11-17', total: null,
  party, net: '20000.00', reason: null, warning: null, duplicate_of: null, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getReport).mockResolvedValue(report())
  vi.mocked(api.getInsights).mockResolvedValue([{ tone: 'down', text: 'The product that fell most is Rice: from ₹2,000 to ₹500.' }])
  vi.mocked(api.listEntries).mockResolvedValue([
    entry('a', 'Meena Stores'), entry('b', 'Lotus Hotel'), entry('c', 'Lotus Returns', { kind: 'credit_note', net: '-5000.00' }), entry('d', 'Salem Rice Mill', { section: 'purchase', net: '11500.00' }),
  ])
})

it('shows the year in five figures and never calls the difference profit', async () => {
  render(<BusinessPage />)
  const figure = (await screen.findByText('Sales minus purchases')).closest('div')!
  expect(figure).toHaveTextContent('₹97,500')
  expect(screen.getByText('Tax on sales').closest('div')).toHaveTextContent('₹26,095')
  expect(screen.getByText(/is not profit/)).toHaveTextContent('In all of 2025-26: sales ₹14,000, purchases ₹6,000.')
})

it('lists the months so far with changes in words, and leaves the future out', async () => {
  render(<BusinessPage />)
  const row = await screen.findByRole('row', { name: /November 2026/ })
  expect(row).toHaveTextContent('down 42.3% on the month before, up 50% on last year')
  expect(screen.getByRole('row', { name: /December 2026/ })).toHaveTextContent('so far')
  expect(screen.queryByRole('row', { name: /January 2027/ })).not.toBeInTheDocument()
})

it.each(['the table', 'the chart'])('opens the invoices behind a month from %s', async (from) => {
  render(<BusinessPage />)
  await screen.findByText('Month by month')
  await userEvent.click(from === 'the table'
    ? screen.getByRole('button', { name: 'Show 3 of November 2026' })
    : screen.getByRole('button', { name: 'November 2026: sales ₹15,000, purchases ₹11,500' }))
  const names = ['Lotus Hotel', 'Lotus Returns', 'Salem Rice Mill']
  for (const name of names) expect(screen.getByRole('link', { name })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Meena Stores' })).not.toBeInTheDocument()
  const credit = screen.getByRole('link', { name: 'Lotus Returns' }).closest('li')!
  expect(credit).toHaveTextContent('credit note')
  expect(credit).toHaveTextContent('-₹5,000')
})

it('lists what is left out and what is worth a look', async () => {
  render(<BusinessPage />)
  const left = (await screen.findByRole('heading', { name: '1 document not included' })).closest('section')!
  expect(within(left).getByRole('link', { name: 'x4.png' })).toHaveAttribute('href', '#/doc/x')
  expect(left).toHaveTextContent('The invoice date could not be read')
  expect(screen.getByText('The buyer on this invoice is you. Is it a purchase?')).toBeInTheDocument()
})

it('says what changed, and still opens when that part fails', async () => {
  const { unmount } = render(<BusinessPage />)
  expect(await screen.findByText(/The product that fell most is Rice/)).toBeInTheDocument()
  unmount()
  vi.mocked(api.getInsights).mockRejectedValue(new Error('no'))
  render(<BusinessPage />)
  expect(await screen.findByText('Month by month')).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'What changed' })).not.toBeInTheDocument()
})

it('changes the year and downloads the shown one', async () => {
  render(<BusinessPage />)
  const pick = await screen.findByLabelText('Financial year')
  expect(within(pick).getAllByRole('option').map((o) => o.textContent)).toEqual(['2026-27', '2025-26'])
  expect(screen.getByRole('link', { name: 'Download report (PDF)' })).toHaveAttribute('href', '/api/business/report/export?format=pdf&year=2026')
  await userEvent.selectOptions(pick, '2025')
  expect(api.getReport).toHaveBeenLastCalledWith(2025)
})

describe('nothing to show', () => {
  it('points to the uploads when no invoice counts, and still says what was left out', async () => {
    const none = { label: '2026-27', sales: figures(), purchases: figures(), difference: '0.00', tax_difference: '0.00' }
    vi.mocked(api.getReport).mockResolvedValue(report({ totals: none, warnings: [] }))
    render(<BusinessPage />)
    expect(await screen.findByRole('link', { name: 'Add sales and purchases' })).toHaveAttribute('href', '#/books')
    expect(screen.queryByRole('link', { name: /Download/ })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '1 document not included' })).toBeInTheDocument()
  })

  it('shows a failure in words', async () => {
    vi.mocked(api.getReport).mockRejectedValue(new api.ApiError('Storage is unavailable. Try again shortly.', 503))
    render(<BusinessPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Storage is unavailable')
  })
})
