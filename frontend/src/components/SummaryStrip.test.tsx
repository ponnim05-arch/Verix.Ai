import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { DocumentResult } from '../types'
import { SummaryStrip } from './SummaryStrip'

const doc = (over: Partial<DocumentResult> = {}): DocumentResult => ({
  id: 'a', filename: 'a.png', rule_results: [],
  fields: [{ field: 'total', original_value: '1', final_value: '1', status: 'verified' }],
  ...over,
})
const summary = { fields: 9, verified: 4, healed: 1, derived: 2, from_history: 1, not_recoverable: 1, validations_failed: 2, attempts: 5 }

describe('SummaryStrip', () => {
  it('shows every count from the summary under the status names, and the outcome', () => {
    render(<SummaryStrip doc={doc({ summary, outcome: 'partial' })} />)
    const strip = screen.getByRole('region', { name: 'Document summary' })
    const value = (label: string) => within(strip).getByText(label, { selector: 'dt' }).nextElementSibling!.textContent
    expect(value('Fields')).toBe('9')
    expect(value('Verified')).toBe('4')
    expect(value('Auto-healed')).toBe('1')
    expect(value('Derived (calculated)')).toBe('2')
    expect(value('Filled from history')).toBe('1')
    expect(value('Not recoverable')).toBe('1')
    expect(value('Checks failed')).toBe('2')
    expect(value('Recovery attempts')).toBe('5')
    expect(within(strip).getByText('Partial', { selector: '.chip' })).toHaveClass('chip-filled')
  })

  it('never colours the overall outcome with the verified green', () => {
    const { rerender } = render(<SummaryStrip doc={doc({ outcome: 'complete', summary: { ...summary, not_recoverable: 0 } })} />)
    expect(screen.getByText('Complete', { selector: '.chip' })).not.toHaveClass('chip-verified')
    rerender(<SummaryStrip doc={doc({ outcome: 'failed', summary })} />)
    expect(screen.getByText('Failed', { selector: '.chip' })).toHaveClass('chip-failed')
    rerender(<SummaryStrip doc={doc({ processing: 'running', outcome: 'processing', summary })} />)
    expect(screen.getByText('Processing', { selector: '.chip' })).toHaveClass('chip-neutral')
  })
})
