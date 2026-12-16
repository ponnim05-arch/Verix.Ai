import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord, Validation } from '../types'
import { sortValidations } from '../lib/fields'
import { ValidationChecks, ValidationDetails } from './ValidationDetails'

const failed: Validation = {
  rule: 'totals', label: 'Totals check', status: 'failed', severity: 'error',
  fields: ['subtotal', 'total'],
  actual: { subtotal: 'Rs. 21,186.00', total: null },
  expected: 'subtotal + tax equals total (within 1.00)',
  reason: 'Cannot be checked: total could not be read.',
  suggestion: 'The agent could not read total and tried other strategies.',
  attempted: ['enhance_reocr', 'vision_model'],
}
const passed: Validation = {
  rule: 'date', label: 'Date check', status: 'passed', severity: 'error', fields: ['date'], actual: { date: '14/03/2025' },
  expected: 'a real calendar date', reason: '2025-03-14 is a valid past date', suggestion: 'The check passed, so the agent did nothing further.', attempted: [],
}
const na: Validation = { ...passed, rule: 'gstin', label: 'GSTIN check', status: 'not_applicable', fields: ['gstin'], actual: { gstin: null }, reason: 'This rule is switched off.' }
const warn: Validation = { ...failed, rule: 'gst_rate', label: 'GST rate check', severity: 'warning', attempted: [] }

const field = (name: string, over: Partial<FieldRecord> = {}): FieldRecord => ({ field: name, original_value: null, final_value: null, status: 'not_recoverable', ...over })

describe('ValidationDetails', () => {
  it('shows the rule, its status with text, the severity, what was read, what was expected, why and what the agent did', () => {
    render(<ValidationDetails validation={failed} fields={[field('subtotal'), field('total')]} />)
    expect(screen.getByRole('heading', { name: 'Totals check' })).toBeInTheDocument()
    expect(screen.getByText('Failed')).toBeInTheDocument()
    expect(screen.getByText('Severity: Error')).toBeInTheDocument()
    expect(screen.getByText('Rs. 21,186.00')).toBeInTheDocument()
    expect(screen.getByText('Not read')).toBeInTheDocument()
    expect(screen.getByText('subtotal + tax equals total (within 1.00)')).toBeInTheDocument()
    expect(screen.getByText('Cannot be checked: total could not be read.')).toBeInTheDocument()
    expect(screen.getByText(/could not read total and tried other strategies/)).toBeInTheDocument()
  })

  it('names the recovery methods that were tried and the statuses of the fields it covers', () => {
    render(<ValidationDetails validation={failed} fields={[field('subtotal'), field('total', { status: 'verified' })]} />)
    expect(screen.getByText('Tried: Enhanced re-read, Vision model')).toBeInTheDocument()
    const states = screen.getByText('Current state').nextElementSibling as HTMLElement
    expect(within(states).getByText('Not recoverable')).toBeInTheDocument()
    expect(within(states).getByText('Verified')).toBeInTheDocument()
  })

  it('says what came of each attempt and never claims a fill that did not happen', () => {
    const gstin: Validation = {
      ...failed, rule: 'gstin', label: 'GSTIN check', fields: ['gstin'], actual: { gstin: null },
      attempted: ['vision_model', 'history'],
      tried: ['vision model (skipped: no vision provider)', 'history lookup (no match)'],
    }
    const { container } = render(<ValidationDetails validation={gstin} fields={[field('gstin')]} />)
    expect(screen.getByText('Tried: vision model (skipped: no vision provider), history lookup (no match)')).toBeInTheDocument()
    expect(container.textContent).not.toMatch(/Filled from history|Recovery attempted/)
  })

  it('says plainly when no recovery was attempted', () => {
    render(<ValidationDetails validation={passed} fields={[]} />)
    expect(screen.getByText('No recovery was attempted.')).toBeInTheDocument()
    expect(screen.getByText('Passed')).toBeInTheDocument()
  })

  it('shows not applicable with its own words', () => {
    render(<ValidationDetails validation={na} fields={[]} />)
    expect(screen.getByText('Not applicable')).toBeInTheDocument()
  })
})

describe('ValidationDetails for one field', () => {
  const required: Validation = {
    rule: 'required', label: 'Required fields', status: 'failed', severity: 'error',
    fields: ['invoice_number', 'date', 'total'], failing_fields: ['total'],
    actual: { invoice_number: 'INV-1', date: '14/03/2025', total: null },
    expected: 'every required field is read', reason: 'Not read: total.', suggestion: 'The agent could not read total and will try other strategies.', attempted: [],
  }

  it('names the fields that caused a failed check', () => {
    render(<ValidationDetails validation={required} fields={[]} />)
    expect(screen.getByText('Caused by')).toBeInTheDocument()
    expect(screen.getByText('Caused by').nextElementSibling).toHaveTextContent('Total')
  })

  it('does not flag a field that only appears in the failed check as failed', () => {
    render(<ValidationDetails validation={required} fields={[]} forField="date" />)
    expect(screen.queryByText('Failed')).not.toBeInTheDocument()
    expect(screen.getByText('Failed for another field')).toBeInTheDocument()
    expect(screen.getByText(/This field is not the cause/)).toBeInTheDocument()
  })

  it('flags the field that is itself a cause', () => {
    render(<ValidationDetails validation={required} fields={[]} forField="total" />)
    expect(screen.getByText('Failed')).toBeInTheDocument()
    expect(screen.queryByText(/This field is not the cause/)).not.toBeInTheDocument()
  })

  it('treats every listed field as a cause when the server sent no failing_fields (old payload)', () => {
    const old: Validation = { ...required, failing_fields: undefined }
    render(<ValidationDetails validation={old} fields={[]} forField="date" />)
    expect(screen.getByText('Failed')).toBeInTheDocument()
  })
})

describe('ValidationChecks', () => {
  it('lists failed checks first, errors before warnings, and counts them', () => {
    expect(sortValidations([passed, warn, na, failed]).map((v) => v.rule)).toEqual(['totals', 'gst_rate', 'date', 'gstin'])
    render(<ValidationChecks validations={[passed, warn, na, failed]} fields={[]} />)
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(['Totals check', 'GST rate check', 'Date check', 'GSTIN check'])
    expect(screen.getByText(/2 failed/)).toBeInTheDocument()
    expect(screen.getByText(/1 passed/)).toBeInTheDocument()
  })

  it('opens failed checks and leaves the passed ones closed', () => {
    const { container } = render(<ValidationChecks validations={[passed, failed]} fields={[]} />)
    const open = [...container.querySelectorAll('details.validation')].map((d) => (d as HTMLDetailsElement).open)
    expect(open).toEqual([true, false])
  })

  it('renders nothing when there are no validations', () => {
    const { container } = render(<ValidationChecks validations={[]} fields={[]} />)
    expect(container).toBeEmptyDOMElement()
  })
})
