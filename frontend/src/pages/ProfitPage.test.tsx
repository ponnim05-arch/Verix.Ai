import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { ProfitReport, Statement } from '../apitypes'
import { ProfitPage } from './ProfitPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getProfit: vi.fn(), listExpenses: vi.fn(), addExpense: vi.fn(), deleteExpense: vi.fn(), joinProducts: vi.fn(), keepApart: vi.fn(), separateProduct: vi.fn(),
}))

const row = (sales = '0.00', purchases = '0.00', stock = '0.00', expenses = '0.00', profit = '0.00'): Statement => ({ sales, purchases, stock, expenses, profit })
const months = ['04', '05', '06', '07', '08', '09', '10', '11', '12'].map((m) => `2026-${m}`).concat('2027-01', '2027-02', '2027-03')
const report = (over: Partial<ProfitReport> = {}): ProfitReport => ({
  year: 2026, label: '2026-27', currency: 'INR',
  months: months.map((month) => ({
    month, state: month < '2026-12' ? 'past' : month === '2026-12' ? 'current' : 'future',
    ...(month === '2026-10' ? row('72000.00', '0.00', '-50900.00', '0.00', '21100.00') : month === '2026-11' ? row('26300.00', '0.00', '-19500.00', '12500.00', '-5700.00') : row()),
  })),
  totals: row('134050.00', '184000.00', '78000.00', '12500.00', '15550.00'),
  years: [{ year: 2026, label: '2026-27', ...row('134050.00', '184000.00', '78000.00', '12500.00', '15550.00') }, { year: 2025, label: '2025-26', ...row('6000.00', '14000.00', '0.00', '0.00', '-8000.00') }],
  expense_categories: [{ category: 'Rent', amount: '12500.00' }], never_sold: [], short: [], unclear: [], left_out: 0, same: [], joined: [], ...over,
})
const name = (n: string) => ({ key: n.toLowerCase(), name: n, keys: [n.toLowerCase()] })

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getProfit).mockResolvedValue(report())
  vi.mocked(api.listExpenses).mockResolvedValue([{ id: 'e1', date: '2026-11-02', category: 'Rent', amount: '2000.00', note: 'Shop' }])
  vi.mocked(api.addExpense).mockResolvedValue({ id: 'e2', date: '2026-11-03', category: 'Salaries', amount: '12000', note: '' })
})

it('shows how the profit of the year is made', async () => {
  render(<ProfitPage />)
  expect(await screen.findByRole('heading', { level: 1, name: 'Profit and loss' })).toBeInTheDocument()
  const statement = await screen.findByLabelText('Profit and loss of 2026-27')
  expect(statement).toHaveTextContent('Sales₹1,34,050Less purchases₹1,84,000Plus stock not sold yet₹78,000Less expenses₹12,500Profit₹15,550')
})

it('calls a loss a loss, in the year and in the month', async () => {
  vi.mocked(api.getProfit).mockResolvedValue(report({ totals: row('700.00', '1000.00', '-500.00', '0.00', '-800.00') }))
  render(<ProfitPage />)
  expect(await screen.findByLabelText('Profit and loss of 2026-27')).toHaveTextContent('Less older stock sold₹500Less expenses₹0Loss₹800')
  const november = within(screen.getByRole('region', { name: 'Month by month, 2026-27' })).getByRole('row', { name: /November 2026/ })
  expect(november).toHaveTextContent('Loss ₹5,700')
  expect(within(screen.getByRole('region', { name: 'Month by month, 2026-27' })).getByRole('row', { name: /October 2026/ })).toHaveTextContent('Profit ₹21,100')
})

it('reports every year, changes the year and offers both downloads', async () => {
  render(<ProfitPage />)
  const years = await screen.findByRole('region', { name: 'Year by year' })
  expect(within(years).getByRole('row', { name: /2025-26/ })).toHaveTextContent('Loss ₹8,000')
  expect(screen.getByRole('link', { name: 'Download (PDF)' })).toHaveAttribute('href', '/api/business/profit/export?format=pdf&year=2026')
  expect(screen.getByRole('link', { name: 'Download (CSV)' })).toHaveAttribute('href', '/api/business/profit/export?format=csv&year=2026')
  await userEvent.selectOptions(screen.getByLabelText('Financial year'), '2025-26')
  expect(api.getProfit).toHaveBeenLastCalledWith(2025)
})

it('asks whether two names are one product, only when there is something to ask', async () => {
  const { unmount } = render(<ProfitPage />)
  await screen.findByLabelText('Profit and loss of 2026-27')
  expect(screen.queryByRole('heading', { name: /same product/ })).not.toBeInTheDocument()
  unmount()
  vi.mocked(api.getProfit).mockResolvedValue(report({ same: [{ a: name('Cotton Shirt'), b: name('Mens Cotton Shirt') }] }))
  render(<ProfitPage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Cotton Shirt and Mens Cotton Shirt are the same' }))
  expect(api.joinProducts).toHaveBeenCalledWith(['cotton shirt', 'mens cotton shirt'], 'Cotton Shirt')
  await userEvent.click(await screen.findByRole('button', { name: 'Cotton Shirt and Mens Cotton Shirt are different' }))
  expect(api.keepApart).toHaveBeenCalledWith(['cotton shirt', 'mens cotton shirt'])
})

it('says what the figures rest on, and takes a wrong join back', async () => {
  vi.mocked(api.getProfit).mockResolvedValue(report({
    never_sold: [{ name: 'Office Chair', value: '8000.00' }], short: ['Rice'], unclear: ['Oil'], left_out: 4,
    joined: [{ id: 'p1', name: 'Cotton Shirt', names: ['Cotton Shirt', 'Mens Cotton Shirt'] }],
  }))
  render(<ProfitPage />)
  const notes = await screen.findByRole('region', { name: 'What these figures rest on' })
  expect(notes).toHaveTextContent('4 documents are not counted')
  expect(notes).toHaveTextContent('Office Chair₹8,000')
  expect(notes).toHaveTextContent('Your invoices show more sold than bought: Rice')
  expect(notes).toHaveTextContent('Oil')
  await userEvent.click(within(notes).getByRole('button', { name: 'Separate Cotton Shirt and Mens Cotton Shirt' }))
  expect(api.separateProduct).toHaveBeenCalledWith('p1')
})

it('adds an expense, checks the amount, and deletes after a question', async () => {
  render(<ProfitPage />)
  const amount = await screen.findByLabelText('Amount')
  await userEvent.type(amount, 'abc')
  await userEvent.click(screen.getByRole('button', { name: 'Add expense' }))
  expect(screen.getByRole('alert')).toHaveTextContent('Enter the amount as a number')
  await userEvent.clear(amount)
  await userEvent.type(amount, '₹12,000')
  await userEvent.clear(screen.getByLabelText('For'))
  await userEvent.type(screen.getByLabelText('For'), 'Salaries')
  await userEvent.click(screen.getByRole('button', { name: 'Add expense' }))
  expect(api.addExpense).toHaveBeenCalledWith(expect.objectContaining({ category: 'Salaries', amount: '12000' }))
  await userEvent.click(await screen.findByRole('button', { name: /^Delete Rent of/ }))
  expect(api.deleteExpense).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(api.deleteExpense).toHaveBeenCalledWith('e1')
})

it('explains an empty page', async () => {
  vi.mocked(api.getProfit).mockResolvedValue(report({ totals: row(), years: [{ year: 2026, label: '2026-27', ...row() }] }))
  render(<ProfitPage />)
  expect(await screen.findByRole('heading', { name: 'Nothing to work out for 2026-27 yet' })).toBeInTheDocument()
})
