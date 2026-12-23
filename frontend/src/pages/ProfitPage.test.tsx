import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { BusinessReport, ProfitReport } from '../apitypes'
import { ProfitPage } from './ProfitPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getProfit: vi.fn(), getReport: vi.fn(), listExpenses: vi.fn(), addExpense: vi.fn(), deleteExpense: vi.fn(),
}))

const months = Array.from({ length: 12 }, (_, i) => `${2026 + Math.floor((i + 3) / 12)}-${String(((i + 3) % 12) + 1).padStart(2, '0')}-01`.slice(0, 7))
const clothing = {
  name: 'Clothing', sales: '32000.00', months: months.map((_, i) => (i === 7 ? '32000.00' : '0.00')), cost: '20000.00', profit: '12000.00',
  profit_on: '32000.00', change: { previous_month: '-32.9', last_year: null },
}
const report = (over: Partial<ProfitReport> = {}): ProfitReport => ({
  year: 2026, label: '2026-27', currency: 'INR', months, latest_month: '2026-11', sales: '32000.00', known_sales: '32000.00', cost: '20000.00',
  gross_profit: '12000.00', expenses: '2000.00', expense_categories: [{ category: 'Rent', amount: '1500.00' }, { category: 'Bought for own use', amount: '500.00' }], net_profit: '10000.00',
  departments: [clothing], products: [{ ...clothing, name: 'Shirt', key: 'shirt', department: 'Clothing' }], unknown: [], ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getProfit).mockResolvedValue(report())
  vi.mocked(api.getReport).mockResolvedValue({ years: [2026, 2025] } as unknown as BusinessReport)
  vi.mocked(api.listExpenses).mockResolvedValue([{ id: 'e1', date: '2026-11-02', category: 'Rent', amount: '2000.00', note: 'Shop' }])
  vi.mocked(api.addExpense).mockResolvedValue({ id: 'e2', date: '2026-11-03', category: 'Salaries', amount: '12000', note: '' })
  vi.mocked(api.deleteExpense).mockResolvedValue()
})

const figure = (name: string) => screen.getByText(name, { selector: 'dt' }).nextElementSibling

it('shows the profit on what was sold, not sales minus purchases', async () => {
  render(<ProfitPage />)
  expect(await screen.findByRole('heading', { name: 'Departments' })).toBeInTheDocument()
  expect(figure('Gross profit')).toHaveTextContent('₹12,000')
  expect(figure('Net profit')).toHaveTextContent('₹10,000')
  expect(screen.getByLabelText('Expenses of 2026-27')).toHaveTextContent('Bought for own use₹500')
  const row = within(screen.getByRole('region', { name: 'Departments' })).getByRole('row', { name: /Clothing/ })
  expect(row).toHaveTextContent(/32\.9%/)
  expect(screen.queryByText(/The gross profit covers/)).not.toBeInTheDocument()
})

it('says what is not known instead of guessing', async () => {
  vi.mocked(api.getProfit).mockResolvedValue(report({
    known_sales: '20000.00', net_profit: null, unknown: [{ name: 'Fan', reason: 'No purchase of it was found', sales: '12000.00' }],
  }))
  render(<ProfitPage />)
  expect(await screen.findByRole('heading', { name: 'Sales with no known cost' })).toBeInTheDocument()
  expect(figure('Net profit')).toHaveTextContent('Not known')
  expect(screen.getByText(/The gross profit covers ₹20,000 of ₹32,000 sales/)).toBeInTheDocument()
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

it('changes the year', async () => {
  render(<ProfitPage />)
  await userEvent.selectOptions(await screen.findByLabelText('Financial year'), '2025-26')
  expect(api.getProfit).toHaveBeenLastCalledWith(2025)
})
