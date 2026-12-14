import { fireEvent, render, screen } from '@testing-library/react'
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
  it('shows an unverified field as not verified and keeps the original read for the reviewer', () => {
    render(<FieldTable fields={[needsReview]} />)
    expect(screen.getByText('Not verified')).toBeInTheDocument()
    expect(screen.getByText(/Original read:/)).toBeInTheDocument()
    expect(screen.getByText('Rs. 2,500.00')).toBeInTheDocument()
    expect(screen.getByText('Needs review')).toHaveClass('chip-amber')
  })

  it('shows the final value of a recovered field', () => {
    render(<FieldTable fields={[recovered]} />)
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('Recovered')).toBeInTheDocument()
  })

  it('expands to show every attempt and the verification note', () => {
    render(<FieldTable fields={[recovered]} />)
    expect(screen.queryByText(/Vision model/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /details/i }))
    expect(screen.getByText(/OCR read/)).toBeInTheDocument()
    expect(screen.getByText(/Vision model/)).toBeInTheDocument()
    expect(screen.getByText(/confidence 0.41/)).toBeInTheDocument()
    expect(screen.getByText(/confidence not reported/)).toBeInTheDocument()
    expect(screen.getByText(/matches total 25000.00/)).toBeInTheDocument()
  })

  it('reports the selected field when a row is clicked', () => {
    const onSelect = vi.fn()
    render(<FieldTable fields={[recovered]} onSelect={onSelect} />)
    fireEvent.click(screen.getByText('Total'))
    expect(onSelect).toHaveBeenCalledWith('total')
  })
})
