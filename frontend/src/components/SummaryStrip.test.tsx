import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { DocumentResult } from '../types'
import { SummaryStrip } from './SummaryStrip'

const doc = (over: Partial<DocumentResult> = {}): DocumentResult => ({
  id: 'a', filename: 'a.png', rule_results: [],
  fields: [{ field: 'total', original_value: '1', final_value: '1', status: 'verified' }],
  ...over,
})
const summary = { fields: 7, verified: 4, recovered: 1, pending_verification: 0, needs_review: 1, human_reviewed: 1, rejected: 0, not_processed: 0, validations_failed: 2, recovery_attempts: 5 }

describe('SummaryStrip', () => {
  it('shows every count from the summary under the state names, and the outcome', () => {
    render(<SummaryStrip doc={doc({ summary, outcome: 'needs_review' })} />)
    const strip = screen.getByRole('region', { name: 'Document summary' })
    const value = (label: string) => within(strip).getByText(label, { selector: 'dt' }).nextElementSibling!.textContent
    expect(value('Fields')).toBe('7')
    expect(value('Verified')).toBe('4')
    expect(value('Recovered — verified by rule')).toBe('1')
    expect(value('Needs Human Review')).toBe('1')
    expect(value('Reviewed by you')).toBe('1')
    expect(value('Checks failed')).toBe('2')
    expect(value('Recovery attempts')).toBe('5')
    expect(within(strip).getByText('Needs Human Review', { selector: '.chip' })).toHaveClass('chip-review')
  })

  it('shows rejected and not processed only when there are some', () => {
    const { rerender } = render(<SummaryStrip doc={doc({ summary })} />)
    expect(screen.queryByText('Rejected', { selector: 'dt' })).not.toBeInTheDocument()
    expect(screen.queryByText('Not Processed', { selector: 'dt' })).not.toBeInTheDocument()
    rerender(<SummaryStrip doc={doc({ summary: { ...summary, rejected: 2, not_processed: 1 } })} />)
    expect(screen.getByText('Rejected', { selector: 'dt' }).nextElementSibling).toHaveTextContent('2')
    expect(screen.getByText('Not Processed', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
  })

  it('colours the outcome chip green only for a verified document', () => {
    const { rerender } = render(<SummaryStrip doc={doc({ outcome: 'verified', summary: { ...summary, verified: 7, recovered: 0, needs_review: 0, human_reviewed: 0 } })} />)
    expect(screen.getByText('Verified', { selector: '.chip' })).toHaveClass('chip-verified')
    rerender(<SummaryStrip doc={doc({ outcome: 'needs_review', summary })} />)
    expect(screen.getByText('Needs Human Review', { selector: '.chip' })).not.toHaveClass('chip-verified')
  })
})
