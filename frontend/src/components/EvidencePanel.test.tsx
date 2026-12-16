import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord, RecoveryEvent } from '../types'
import { EvidencePanel } from './EvidencePanel'

const base: FieldRecord = {
  field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'not_recoverable', reason: 'Nothing else on the page confirms it',
  source: { page: 1, bbox: [10, 20, 110, 60] },
  confidence: { score: 0.42, level: 'low', estimated: true, method: 'm', signals: [{ name: 'ocr', value: 0.6, note: 'OCR word confidence 0.60' }] },
}
const panel = (field?: FieldRecord, events: RecoveryEvent[] = []) => render(<EvidencePanel field={field} imageUrl="/p.png" docName="a.png" events={events} />)

describe('EvidencePanel', () => {
  it('invites a selection when there is no field', () => {
    render(<EvidencePanel imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Select a field to see where it was read.')).toBeInTheDocument()
  })

  it('shows the region crop, the page and the one-page note for a value read from the document', () => {
    panel({ ...base, status: 'verified', final_value: '25,000.00', original_value: '25,000.00', reason: null })
    expect(screen.getByRole('heading', { name: 'Evidence for Total' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Source region for Total in a.png' })).toBeInTheDocument()
    expect(screen.getByText('Page 1')).toBeInTheDocument()
    expect(screen.getByText('Only page 1 of a document is read')).toBeInTheDocument()
    expect(screen.getByText('Verified')).toBeInTheDocument()
  })

  it('says so, and draws no crop, when the field has no source region', () => {
    panel({ ...base, source: null })
    expect(screen.getByText('No source region was found for this field')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Source region/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Page 1')).not.toBeInTheDocument()
  })

  it('shows the reason a field is not recoverable', () => {
    panel(base)
    expect(screen.getAllByText('Not recoverable').length).toBeGreaterThan(0)
    expect(screen.getByText('Nothing else on the page confirms it')).toBeInTheDocument()
    expect(screen.getByText('Rs. 2,5O0')).toBeInTheDocument()
    expect(screen.queryByText('Final value')).not.toBeInTheDocument()
  })

  it('shows before and after, and the method, for a healed value', () => {
    panel({ ...base, status: 'healed', final_value: '25,000.00', method: 'enhance_reocr', reason: null,
      evidence: { kind: 'document', page: 1, bbox: [10, 20, 110, 60] }, checks_passed: ['totals add up'] })
    const before = screen.getByRole('group', { name: 'Before and after' })
    expect(within(before).getByText('Before')).toBeInTheDocument()
    expect(within(before).getByText('Rs. 2,5O0')).toBeInTheDocument()
    expect(within(before).getByText('After')).toBeInTheDocument()
    expect(within(before).getByText('25,000.00')).toBeInTheDocument()
    expect(within(before).getByText('Enhanced re-read')).toBeInTheDocument()
    expect(screen.getByText('Auto-healed')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Source region for Total in a.png' })).toBeInTheDocument()
  })

  it('shows the formula and its inputs for a derived value, without a crop, and never calls it verified', () => {
    panel({
      ...base, status: 'derived', method: 'derive', final_value: '25,000.00', original_value: null, source: null, reason: null,
      evidence: { kind: 'formula', formula: 'subtotal + tax', inputs: { subtotal: '21,186.00', tax: '3,814.00' } },
    })
    expect(screen.getByText('Derived')).toBeInTheDocument()
    expect(screen.getByText('Calculated as subtotal + tax')).toBeInTheDocument()
    const inputs = screen.getByRole('list', { name: 'Inputs' })
    expect(within(inputs).getByText('Subtotal')).toBeInTheDocument()
    expect(within(inputs).getByText('21,186.00')).toBeInTheDocument()
    expect(within(inputs).getByText('GST')).toBeInTheDocument()
    expect(within(inputs).getByText('3,814.00')).toBeInTheDocument()
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.queryByText('Verified')).not.toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Source region/ })).not.toBeInTheDocument()
  })

  it('shows the source documents and a note for a value filled from history', () => {
    panel({
      field: 'vendor_name', original_value: null, final_value: 'Asha Traders', status: 'from_history', method: 'history',
      evidence: { kind: 'history', source_documents: ['abc123', 'def456'], note: 'Same GSTIN in both earlier documents' },
    })
    expect(screen.getAllByText('Filled from history').length).toBeGreaterThan(0)
    expect(screen.getByText('Same GSTIN in both earlier documents')).toBeInTheDocument()
    expect(screen.getAllByRole('link').map((l) => l.getAttribute('href'))).toEqual(['#/doc/abc123', '#/doc/def456'])
    expect(screen.getByText('Asha Traders')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Source region/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Verified')).not.toBeInTheDocument()
  })

  it('lists every attempt, failed ones with the reason they failed', () => {
    const attempt = (over: Partial<RecoveryEvent>): RecoveryEvent => ({
      id: 'r0-total-1', run: 0, at: '2026-12-15T14:28:10Z', field: 'total', attempt: 1, original_value: 'Rs. 2,5O0',
      detected_error: 'Amounts do not add up', error_category: 'arithmetic_mismatch', diagnosis: 'The total may be misread.',
      method: 'enhance_reocr', recovered_value: null, confidence_before: null, confidence_after: null,
      validation_result: 'not_checked', outcome: 'unsuccessful', ...over,
    })
    panel({ ...base, status: 'healed', final_value: '25,000.00', method: 'alt_ocr', reason: null }, [
      attempt({}),
      attempt({ id: 'r0-total-2', attempt: 2, method: 'alt_ocr', recovered_value: '25,000.00', validation_result: 'passed', outcome: 'recovered' }),
      attempt({ id: 'x', field: 'tax', attempt: 1 }),
    ])
    const items = screen.getAllByRole('listitem', { name: /Attempt/ })
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Attempted but unsuccessful')
    expect(items[0]).toHaveTextContent('Why it did not work')
    expect(items[1]).toHaveTextContent('Recovery successful')
  })

  it('falls back to the field\'s own attempt history when there are no recovery events', () => {
    panel({ ...base, status: 'healed', final_value: '25,000.00', method: 'alt_ocr', reason: null,
      recovery_history: [{ attempt: 1, method: 'enhance_reocr', result: null, confidence: null }] })
    expect(screen.getByRole('list', { name: 'Recovery trail' })).toBeInTheDocument()
  })
})
