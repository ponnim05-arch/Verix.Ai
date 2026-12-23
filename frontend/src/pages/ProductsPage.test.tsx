import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { ProductRow } from '../apitypes'
import { ProductsPage } from './ProductsPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listProducts: vi.fn(), getProfile: vi.fn(), saveProduct: vi.fn(), keepApart: vi.fn(),
}))

const row = (key: string, name: string, over: Partial<ProductRow> = {}): ProductRow => ({
  id: null, key, name, department: null, use: 'stock', names: [{ key, name }], sold: '0.00', bought: '0.00', suggestion: null, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getProfile).mockResolvedValue({ name: 'Asha Traders', gstin: null, currency: 'INR', year_start_month: 4 })
  vi.mocked(api.saveProduct).mockResolvedValue()
  vi.mocked(api.keepApart).mockResolvedValue()
  vi.mocked(api.listProducts).mockResolvedValue({
    products: [
      row('cotton shirt', 'Cotton Shirt', { sold: '32000.00', department: 'Clothing' }),
      row('mens cotton shirt', 'Mens Cotton Shirt', { bought: '50000.00', suggestion: { key: 'cotton shirt', name: 'Cotton Shirt' } }),
    ],
    departments: ['Clothing', 'Grocery'],
  })
})

it('joins two names once a person says they are the same, and keeps the department', async () => {
  render(<ProductsPage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Mens Cotton Shirt and Cotton Shirt are the same' }))
  expect(api.saveProduct).toHaveBeenCalledWith({ keys: ['mens cotton shirt', 'cotton shirt'], name: 'Cotton Shirt', department: 'Clothing', use: 'stock' })
})

it('never joins them by itself, and remembers that they are different', async () => {
  render(<ProductsPage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Mens Cotton Shirt and Cotton Shirt are different' }))
  expect(api.keepApart).toHaveBeenCalledWith(['mens cotton shirt', 'cotton shirt'])
  expect(api.saveProduct).not.toHaveBeenCalled()
})

it('saves a department when the field is left, and not when nothing changed', async () => {
  render(<ProductsPage />)
  const field = await screen.findByLabelText('Department of Mens Cotton Shirt')
  await userEvent.type(field, ' Clothing {Enter}')
  await waitFor(() => expect(api.saveProduct).toHaveBeenCalledWith({ keys: ['mens cotton shirt'], name: 'Mens Cotton Shirt', department: 'Clothing', use: 'stock' }))
  vi.mocked(api.saveProduct).mockClear()
  await userEvent.click(screen.getByLabelText('Department of Cotton Shirt'))
  await userEvent.tab()
  expect(api.saveProduct).not.toHaveBeenCalled()
})

it('marks a product as a service, searches, and shows a failure', async () => {
  render(<ProductsPage />)
  vi.mocked(api.saveProduct).mockRejectedValueOnce(new Error('The product was not saved.'))
  await userEvent.selectOptions(await screen.findByLabelText('Use of Cotton Shirt'), 'service')
  expect(api.saveProduct).toHaveBeenCalledWith(expect.objectContaining({ use: 'service' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('The product was not saved.')
  await userEvent.type(screen.getByLabelText('Search by name or department'), 'mens')
  expect(within(screen.getByRole('region', { name: '2 products' })).getAllByRole('listitem')).toHaveLength(1)
})

it('explains an empty page', async () => {
  vi.mocked(api.listProducts).mockResolvedValue({ products: [], departments: [] })
  render(<ProductsPage />)
  expect(await screen.findByRole('heading', { name: 'No products yet' })).toBeInTheDocument()
})
