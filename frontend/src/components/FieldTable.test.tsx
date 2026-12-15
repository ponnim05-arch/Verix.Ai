import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { FieldRecord } from '../types'
import { FieldTable } from './FieldTable'

const needsReview: FieldRecord = {
  field: 'total',
  original_value: 'Rs. 2,500.00',
  final_value: null,
  status: 'needs_review',
  recovery_history: [],
}

const recovered: FieldRecord = {
  field: 'total',
  original_value: 'Rs. 2,500.00',
  final_value: '25,000.00',
  status: 'recovered_verified',
  verification: 'subtotal 21186 + tax 3814 = 25000 matches total 25000.00',
  recovery_history: [
    { attempt: 1, method: 'ocr', result: 'Rs. 2,500.00', confidence: 0.41 },
    { attempt: 2, method: 'vision_model', result: '25,000.00', confidence: null },
  ],
}

describe('FieldTable', () => {
  it('shows an unverified field as not verified and keeps the machine reading for the reviewer', () => {
    render(<FieldTable fields={[needsReview]} />)
    expect(screen.getByText('Not verified')).toBeInTheDocument()
    expect(screen.getByText(/Read as/)).toBeInTheDocument()
    expect(screen.getByText('Rs. 2,500.00')).toBeInTheDocument()
    expect(screen.getByText('Needs review')).toHaveClass('chip-review')
  })

  it('says Not read, and invents nothing, when there was no reading', () => {
    render(<FieldTable fields={[{ ...needsReview, original_value: null }]} />)
    expect(screen.getByText('Not read')).toBeInTheDocument()
    expect(screen.getByText('Not verified')).toBeInTheDocument()
  })

  it('shows the final value of a recovered field', () => {
    render(<FieldTable fields={[recovered]} />)
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('Recovered')).toBeInTheDocument()
  })

  it('expands to show before and after, every attempt and the verification note', async () => {
    render(<FieldTable fields={[recovered]} />)
    expect(screen.queryByText(/Vision model/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /why/i }))
    expect(screen.getByText('Original reading')).toBeInTheDocument()
    expect(screen.getByText(/OCR read/)).toBeInTheDocument()
    expect(screen.getByText(/Vision model/)).toBeInTheDocument()
    expect(screen.getByText(/confidence 0.41/)).toBeInTheDocument()
    expect(screen.getByText(/confidence not reported/)).toBeInTheDocument()
    expect(screen.getByText(/matches total 25000.00/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /why/i })).toHaveAttribute('aria-expanded', 'true')
  })

  it('lists only the rule results that mention the field', async () => {
    const rules = [
      { name: 'totals', passed: false, detail: 'sum does not match', fields: ['total', 'subtotal'] },
      { name: 'gstin', passed: true, detail: 'format ok', fields: ['gstin'] },
    ]
    render(<FieldTable fields={[needsReview]} rules={rules} />)
    await userEvent.click(screen.getByRole('button', { name: /why/i }))
    expect(screen.getByText(/sum does not match/)).toBeInTheDocument()
    expect(screen.queryByText(/format ok/)).not.toBeInTheDocument()
  })

  it('reports the selected field when a row is clicked', () => {
    const onSelect = vi.fn()
    render(<FieldTable fields={[recovered]} onSelect={onSelect} />)
    fireEvent.click(screen.getByText('Total'))
    expect(onSelect).toHaveBeenCalledWith('total')
  })

  it('offers the review form on a needs_review row only, and sends the choice with the field name', async () => {
    const onReview = vi.fn().mockResolvedValue(undefined)
    render(<FieldTable fields={[recovered, { ...needsReview, field: 'gstin' }]} onReview={onReview} />)
    const rows = screen.getAllByRole('listitem').filter((li) => li.hasAttribute('data-field'))
    expect(within(rows[0]).queryByRole('button', { name: /confirm reading/i })).not.toBeInTheDocument()
    await userEvent.click(within(rows[1]).getByRole('button', { name: /confirm reading/i }))
    expect(onReview).toHaveBeenCalledWith('gstin', { decision: 'confirmed', value: 'Rs. 2,500.00' })
  })
})
