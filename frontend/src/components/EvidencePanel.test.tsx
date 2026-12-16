import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { EvidencePanel } from './EvidencePanel'

const base: FieldRecord = {
  field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'not_recoverable',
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
    expect(screen.getByText('Not recoverable')).toBeInTheDocument()
    expect(screen.getByText('OCR word confidence 0.60')).toBeInTheDocument()
  })

  it('shows the verified final value next to the original reading', () => {
    render(<EvidencePanel field={{ ...base, status: 'healed', final_value: '25,000.00' }} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('Auto-healed')).toBeInTheDocument()
  })

  it('says so, and draws no crop, when the field has no source region', () => {
    render(<EvidencePanel field={{ ...base, source: null }} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('No source region was found for this field')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Source region/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Page 1')).not.toBeInTheDocument()
  })

  it('says why a field could not be recovered', () => {
    render(<EvidencePanel field={{ ...base, reason: 'Not found on the document' }} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Not found on the document')).toBeInTheDocument()
  })

  it('shows the formula behind a derived value and never calls it verified', () => {
    const derived: FieldRecord = {
      ...base, status: 'derived', method: 'derive', final_value: '25,000.00', source: null,
      evidence: { kind: 'formula', formula: 'subtotal + tax', inputs: { subtotal: '21,186.00', tax: '3,814.00' } },
    }
    render(<EvidencePanel field={derived} imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Derived (calculated)')).toBeInTheDocument()
    expect(screen.getByText('Calculated as subtotal + tax')).toBeInTheDocument()
    expect(screen.queryByText('Verified')).not.toBeInTheDocument()
  })

  it('invites a selection when there is no field', () => {
    render(<EvidencePanel imageUrl="/p.png" docName="a.png" />)
    expect(screen.getByText('Select a field to see where it was read.')).toBeInTheDocument()
  })
})
