import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { StatusChip } from './StatusChip'

const field = (over: Partial<FieldRecord>): FieldRecord => ({ field: 'total', original_value: '1', final_value: null, status: 'needs_review', ...over })
const review = { at: 't', decision: 'confirmed' as const, value: '1' }
const suggestion = { value: '2', method: 'arithmetic' as const, validation: 'not_checked' as const, basis: 'b', at: 't' }

describe('StatusChip', () => {
  it('shows verified in the verified colour', () => {
    render(<StatusChip field={field({ status: 'verified', state: 'verified' })} />)
    expect(screen.getByText('Verified')).toHaveClass('chip-verified')
  })

  it('shows a recovered field as verified by rule, in the tide colour', () => {
    render(<StatusChip field={field({ status: 'recovered_verified', state: 'recovered' })} />)
    expect(screen.getByText('Recovered — verified by rule')).toHaveClass('chip-recovered')
  })

  it('shows a pending suggestion in amber, never green', () => {
    render(<StatusChip field={field({ state: 'pending_verification', suggestion })} />)
    const chip = screen.getByText('Recovered — Pending Verification')
    expect(chip).toHaveClass('chip-pending')
    expect(chip).not.toHaveClass('chip-verified')
    expect(chip).not.toHaveClass('chip-recovered')
  })

  it('shows needs_review as Needs Human Review in saffron', () => {
    render(<StatusChip field={field({ state: 'needs_review' })} />)
    expect(screen.getByText('Needs Human Review')).toHaveClass('chip-review')
  })

  it('shows a reviewed field as Reviewed by you in indigo, never as verified or recovered', () => {
    render(<StatusChip field={field({ state: 'human_reviewed', review })} />)
    const chip = screen.getByText('Reviewed by you')
    expect(chip).toHaveClass('chip-reviewed')
    expect(chip).not.toHaveClass('chip-verified')
    expect(chip).not.toHaveClass('chip-recovered')
  })

  it('shows rejected and not processed as quiet chips', () => {
    const { rerender } = render(<StatusChip field={field({ state: 'rejected', review: { ...review, decision: 'rejected' } })} />)
    expect(screen.getByText('Rejected')).toHaveClass('chip-rejected')
    rerender(<StatusChip field={field({ state: 'not_processed' })} />)
    expect(screen.getByText('Not Processed')).toHaveClass('chip-neutral')
  })

  it('falls back to status, review and suggestion when the server sent no state', () => {
    const { rerender } = render(<StatusChip field={field({ status: 'verified' })} />)
    expect(screen.getByText('Verified')).toBeInTheDocument()
    rerender(<StatusChip field={field({ review })} />)
    expect(screen.getByText('Reviewed by you')).toBeInTheDocument()
    rerender(<StatusChip field={field({})} />)
    expect(screen.getByText('Needs Human Review')).toBeInTheDocument()
  })

  it('ignores a green state on a field the server did not verify', () => {
    render(<StatusChip field={field({ status: 'needs_review', state: 'verified' })} />)
    expect(screen.queryByText('Verified')).not.toBeInTheDocument()
    expect(screen.getByText('Needs Human Review')).toHaveClass('chip-review')
  })
})
