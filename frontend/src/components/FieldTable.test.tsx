import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { FieldRecord, RecoveryEvent, Validation2 } from '../types'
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
    expect(screen.getByText('Needs Human Review')).toHaveClass('chip-review')
  })

  it('says Not read, and invents nothing, when there was no reading', () => {
    render(<FieldTable fields={[{ ...needsReview, original_value: null }]} />)
    expect(screen.getByText('Not read')).toBeInTheDocument()
    expect(screen.getByText('Not verified')).toBeInTheDocument()
  })

  it('shows the final value of a recovered field', () => {
    render(<FieldTable fields={[recovered]} />)
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('Recovered — verified by rule')).toBeInTheDocument()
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

  it('shows each field\'s confidence next to its status, and says so when nothing was read', () => {
    const read: FieldRecord = { ...recovered, confidence: { score: 0.86, level: 'high', estimated: true, method: 'm', signals: [] } }
    render(<FieldTable fields={[read, { ...needsReview, field: 'gstin', original_value: null, confidence: null }]} />)
    expect(screen.getByText('86%')).toBeInTheDocument()
    expect(screen.getByText('estimate')).toBeInTheDocument()
    expect(screen.getByText('No confidence (not read)')).toBeInTheDocument()
  })

  describe('filters', () => {
    const conf = (level: 'high' | 'medium' | 'low', score: number) => ({ score, level, estimated: true, method: 'm', signals: [] })
    const fields: FieldRecord[] = [
      { ...recovered, field: 'date', state: 'recovered', confidence: conf('high', 0.9) },
      { ...needsReview, field: 'tax', state: 'needs_review', confidence: conf('low', 0.3) },
      { ...needsReview, field: 'gstin', state: 'pending_verification', original_value: null, confidence: null },
    ]

    it('shows only low-confidence fields when asked, and says how many', async () => {
      render(<FieldTable fields={fields} />)
      await userEvent.click(screen.getByRole('button', { name: 'Low confidence only' }))
      expect(screen.getByRole('button', { name: 'Low confidence only' })).toHaveAttribute('aria-pressed', 'true')
      expect(screen.getByRole('button', { name: 'GST' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Date' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'GSTIN' })).not.toBeInTheDocument()
      expect(screen.getByRole('status')).toHaveTextContent('Showing 1 of 3 fields')
      await userEvent.click(screen.getByRole('button', { name: 'Low confidence only' }))
      expect(screen.getByRole('button', { name: 'Date' })).toBeInTheDocument()
    })

    it('says so when the filter hides everything', async () => {
      render(<FieldTable fields={[fields[0]]} />)
      await userEvent.click(screen.getByRole('button', { name: 'Low confidence only' }))
      expect(screen.getByText('No fields match this filter.')).toBeInTheDocument()
    })

    it('filters by state with a select that lists only the states present', async () => {
      render(<FieldTable fields={fields} />)
      const select = screen.getByRole('combobox', { name: 'Status' })
      expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
        'All statuses', 'Recovered — verified by rule', 'Recovered — Pending Verification', 'Needs Human Review',
      ])
      await userEvent.selectOptions(select, 'pending_verification')
      expect(screen.getByRole('button', { name: 'GSTIN' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'GST' })).not.toBeInTheDocument()
    })
  })

  it('marks the selected row and selects with the keyboard', async () => {
    const onSelect = vi.fn()
    const { rerender } = render(<FieldTable fields={[recovered, { ...needsReview, field: 'gstin' }]} selected="total" onSelect={onSelect} />)
    expect(screen.getByRole('button', { name: 'Total' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'GSTIN' })).toHaveAttribute('aria-pressed', 'false')
    screen.getByRole('button', { name: 'GSTIN' }).focus()
    await userEvent.keyboard('{Enter}')
    expect(onSelect).toHaveBeenCalledWith('gstin')
    rerender(<FieldTable fields={[recovered, { ...needsReview, field: 'gstin' }]} selected="gstin" onSelect={onSelect} />)
    expect(screen.getByRole('button', { name: 'GSTIN' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('names a pending suggestion as unverified in the row', () => {
    const pending: FieldRecord = { ...needsReview, state: 'pending_verification', suggestion: { value: '25,000.00', method: 'arithmetic', validation: 'not_checked', basis: 'b', at: 't' } }
    render(<FieldTable fields={[pending]} />)
    expect(screen.getByText('Recovered — Pending Verification')).toHaveClass('chip-pending')
    expect(screen.getByText(/Machine suggestion \(not verified\)/)).toBeInTheDocument()
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
  })

  describe('the Why panel', () => {
    const validation: Validation2 = {
      rule: 'totals', label: 'Totals check', status: 'failed', severity: 'error', fields: ['total'],
      actual: { total: null }, expected: 'subtotal + tax equals total', reason: 'Cannot be checked: total could not be read.',
      suggestion: 'Retry recovery.', attempted: ['enhance_reocr'],
    }
    const event: RecoveryEvent = {
      id: 'r0-total-1', run: 0, at: '2026-12-15T14:28:10Z', field: 'total', attempt: 1, original_value: null,
      detected_error: 'No legible text was read for the total', error_category: 'unreadable_region', diagnosis: 'The region may be blurred.',
      method: 'enhance_reocr', recovered_value: null, confidence_before: null, confidence_after: null,
      validation_result: 'not_checked', outcome: 'human_review_required',
    }

    it('explains the checks that cover the field, with what was expected and what to do', async () => {
      render(<FieldTable fields={[needsReview]} validations={[validation, { ...validation, rule: 'date', label: 'Date check', fields: ['date'] }]} />)
      await userEvent.click(screen.getByRole('button', { name: /why/i }))
      expect(screen.getByRole('heading', { name: 'Totals check' })).toBeInTheDocument()
      expect(screen.queryByRole('heading', { name: 'Date check' })).not.toBeInTheDocument()
      expect(screen.getByText('Cannot be checked: total could not be read.')).toBeInTheDocument()
      expect(screen.getByText('Recovery attempted: Enhanced re-read')).toBeInTheDocument()
    })

    it('lists a failed check that only covers a verified field without calling that field failed', async () => {
      const date: FieldRecord = { field: 'date', original_value: '14/03/2025', final_value: '14/03/2025', status: 'verified', recovery_history: [] }
      const required: Validation2 = { ...validation, rule: 'required', label: 'Required fields', fields: ['date', 'total'], failing_fields: ['total'], reason: 'Not read: total.' }
      render(<FieldTable fields={[date, needsReview]} validations={[required]} />)
      await userEvent.click(screen.getAllByRole('button', { name: /why/i })[0])
      expect(screen.getByRole('heading', { name: 'Required fields' })).toBeInTheDocument()
      expect(screen.getByText('Failed for another field')).toBeInTheDocument()
      expect(screen.queryByText('Failed')).not.toBeInTheDocument()
    })

    it('shows the recovery events of that field only, as a timeline', async () => {
      render(<FieldTable fields={[needsReview]} events={[event, { ...event, id: 'x', field: 'date', diagnosis: 'Other field.' }]} />)
      await userEvent.click(screen.getByRole('button', { name: /why/i }))
      expect(screen.getByText('Initial processing')).toBeInTheDocument()
      expect(screen.getByText(/The region may be blurred/)).toBeInTheDocument()
      expect(screen.queryByText(/Other field/)).not.toBeInTheDocument()
      expect(screen.getByText('Human review required')).toBeInTheDocument()
    })

    it('shows the suggestion and the confidence signals', async () => {
      const f: FieldRecord = {
        ...needsReview, state: 'pending_verification',
        suggestion: { value: '25,000.00', method: 'arithmetic', validation: 'not_checked', basis: 'subtotal + tax', at: 't' },
        confidence: { score: 0.5, level: 'low', estimated: true, method: 'm', signals: [{ name: 'ocr', value: 0.4, note: 'OCR word confidence 0.40' }] },
      }
      render(<FieldTable fields={[f]} />)
      await userEvent.click(screen.getByRole('button', { name: /why/i }))
      expect(screen.getByText('Machine suggestion — not verified')).toBeInTheDocument()
      expect(screen.getByText('OCR word confidence 0.40')).toBeInTheDocument()
    })
  })
})
