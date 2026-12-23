import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import type { DocumentResult } from '../types'
import { ItemList } from './ItemList'

const doc = (over: Partial<DocumentResult>) => ({ id: 'a', filename: 'x.png', fields: [], rule_results: [], currency: 'INR', ...over }) as DocumentResult

it('lists the items, says which name was hard to read and leaves an unknown quantity unknown', () => {
  render(<ItemList doc={doc({ items: [
    { name: 'Basmati Rice', quantity: '10', unit: 'kg', rate: '100.00', amount: '1000.00', net: '1000.00', sure: true },
    { name: 'Tuor Dal', quantity: null, unit: null, rate: null, amount: '500.00', net: '500.00', sure: false },
  ] })} />)
  expect(screen.getByRole('row', { name: /Basmati Rice/ })).toHaveTextContent('10 kg')
  expect(screen.getByRole('row', { name: /Tuor Dal/ })).toHaveTextContent(/hard to read.*Not known/)
})

it('says why there is no list, or nothing at all', () => {
  const { container, rerender } = render(<ItemList doc={doc({ items: [], items_note: 'The item amounts do not add up to the invoice.' })} />)
  expect(screen.getByText('The item amounts do not add up to the invoice.')).toBeInTheDocument()
  rerender(<ItemList doc={doc({ items: [] })} />)
  expect(container).toBeEmptyDOMElement()
})
