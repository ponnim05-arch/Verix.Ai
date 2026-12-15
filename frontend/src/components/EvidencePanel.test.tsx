import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { EvidencePanel } from './EvidencePanel'

const base: FieldRecord = {
  field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'needs_review', state: 'needs_review',
  source: { page: 1, bbox: [10, 20, 110, 60] },
  confidence: { score: 0.42, level: 'low', estimated: true, method: 'm', signals: [{ name: 'ocr', value: 0.6, note: 'OCR word confidence 0.60' }] },
}

describe('EvidencePanel', () => {
  it('shows the source crop, the readings, the page and the one-page note', () => {
    render(<EvidencePanel field={base} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByRole('heading', { name: 'Evidence for Total' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Source region for Total in a.png' })).toBeInTheDocument()
    expect(screen.getByText('Page 1')).toBeInTheDocument()
    expect(screen.getByText('Only page 1 of a document is read')).toBeInTheDocument()
    expect(screen.getByText('Rs. 2,5O0')).toBeInTheDocument()
    expect(screen.getByText('Original reading')).toBeInTheDocument()
    expect(screen.getByText('Final value')).toBeInTheDocument()
    expect(screen.getByText('Not verified')).toBeInTheDocument()
    expect(screen.getByText('Needs Human Review')).toBeInTheDocument()
    expect(screen.getByText('OCR word confidence 0.60')).toBeInTheDocument()
  })

  it('shows the verified final value next to the original reading', () => {
    render(<EvidencePanel field={{ ...base, status: 'recovered_verified', state: 'recovered', final_value: '25,000.00' }} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('Recovered — verified by rule')).toBeInTheDocument()
  })

  it('says so, and draws no crop, when the field has no source region', () => {
    render(<EvidencePanel field={{ ...base, source: null }} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('No source region was found for this field')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Source region/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Page 1')).not.toBeInTheDocument()
  })

  it('shows a person\'s value as not machine-verified', () => {
    const reviewed: FieldRecord = { ...base, state: 'human_reviewed', review: { at: '2026-12-15T10:00:00Z', decision: 'corrected', value: '25,000.00' } }
    render(<EvidencePanel field={reviewed} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Your value (not machine-verified)')).toBeInTheDocument()
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('Reviewed by you')).toBeInTheDocument()
  })

  it('shows a rejection as the rejected reading, not as a value you entered', () => {
    const rejected: FieldRecord = { ...base, state: 'rejected', review: { at: '2026-12-15T10:00:00Z', decision: 'rejected', value: '(no reading)' } }
    render(<EvidencePanel field={rejected} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Rejected reading')).toBeInTheDocument()
    expect(screen.getByText('(no reading)')).toBeInTheDocument()
    expect(screen.getByText(/Rejected by you/)).toBeInTheDocument()
    expect(screen.queryByText('Your value (not machine-verified)')).not.toBeInTheDocument()
  })

  it('shows what you accepted and the check on it', () => {
    const accepted: FieldRecord = { ...base, state: 'human_reviewed', review: { at: '2026-12-15T10:00:00Z', decision: 'accepted_suggestion', value: '25,000.00', validation: 'failed' } }
    render(<EvidencePanel field={accepted} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Your value fails the checks — still not machine-verified')).toBeInTheDocument()
  })

  it('labels a machine suggestion as not verified', () => {
    const pending: FieldRecord = { ...base, state: 'pending_verification', suggestion: { value: '25,000.00', method: 'arithmetic', validation: 'not_checked', basis: 'subtotal + tax', at: 't' } }
    render(<EvidencePanel field={pending} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Machine suggestion — not verified')).toBeInTheDocument()
  })

  it('invites a selection when there is no field', () => {
    render(<EvidencePanel imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Select a field to see where it was read.')).toBeInTheDocument()
  })
})
