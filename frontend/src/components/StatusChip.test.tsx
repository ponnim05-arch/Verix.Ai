import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { StatusChip } from './StatusChip'

const field = (status: FieldRecord['status'], over: Partial<FieldRecord> = {}): FieldRecord => ({
  field: 'total', original_value: '1', final_value: status === 'not_recoverable' ? null : '1', status, ...over,
})

describe('StatusChip', () => {
  it('shows verified in the verified colour', () => {
    render(<StatusChip field={field('verified')} />)
    expect(screen.getByText('Verified')).toHaveClass('chip-verified')
  })

  it('shows an auto-healed field in teal, never the verified green', () => {
    render(<StatusChip field={field('healed')} />)
    const chip = screen.getByText('Auto-healed')
    expect(chip).toHaveClass('chip-healed')
    expect(chip).not.toHaveClass('chip-verified')
  })

  it('shows a derived field as an outlined teal chip with a calculated note', () => {
    render(<StatusChip field={field('derived', { evidence: { kind: 'formula', formula: 'subtotal + tax' } })} />)
    const chip = screen.getByText('Derived')
    expect(chip).toHaveClass('chip-derived')
    expect(chip).not.toHaveClass('chip-verified')
    expect(screen.getByText('calculated')).toBeInTheDocument()
  })

  it('shows a value filled from history in blue-grey and links the source document', () => {
    render(<StatusChip field={field('from_history', { evidence: { kind: 'history', source_documents: ['abc123', 'def456'] } })} />)
    const chip = screen.getByText('Filled from history')
    expect(chip).toHaveClass('chip-history')
    expect(chip).not.toHaveClass('chip-verified')
    const links = screen.getAllByRole('link')
    expect(links.map((l) => l.getAttribute('href'))).toEqual(['#/doc/abc123', '#/doc/def456'])
  })

  it('shows a history value without a recorded source as plain text', () => {
    render(<StatusChip field={field('from_history', { evidence: { kind: 'history' } })} />)
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('shows a not recoverable field in grey and amber with its reason', () => {
    render(<StatusChip field={field('not_recoverable', { reason: 'The total is smudged and nothing else confirms it' })} />)
    expect(screen.getByText('Not recoverable')).toHaveClass('chip-unrecovered')
    expect(screen.getByText('The total is smudged and nothing else confirms it')).toBeInTheDocument()
  })

  it('is green for verified and for nothing else', () => {
    for (const status of ['healed', 'derived', 'from_history', 'not_recoverable'] as const) {
      const { container, unmount } = render(<StatusChip field={field(status)} />)
      expect(container.querySelector('.chip-verified')).toBeNull()
      unmount()
    }
  })

  it('can leave the note out where the detail is shown beside it', () => {
    render(<StatusChip field={field('not_recoverable', { reason: 'because' })} plain />)
    expect(screen.queryByText('because')).not.toBeInTheDocument()
  })
})
