import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { StatusChip } from './StatusChip'

describe('StatusChip', () => {
  it('shows verified in the verified colour', () => {
    render(<StatusChip status="verified" />)
    expect(screen.getByText('Verified')).toHaveClass('chip-verified')
  })

  it('shows a recovered field as Recovered', () => {
    render(<StatusChip status="recovered_verified" />)
    expect(screen.getByText('Recovered')).toHaveClass('chip-recovered')
  })

  it('shows needs_review as saffron', () => {
    render(<StatusChip status="needs_review" />)
    expect(screen.getByText('Needs review')).toHaveClass('chip-review')
  })

  it('shows a reviewed field as Reviewed by you in indigo, never as verified or recovered', () => {
    render(<StatusChip status="needs_review" reviewed />)
    const chip = screen.getByText('Reviewed by you')
    expect(chip).toHaveClass('chip-reviewed')
    expect(chip).not.toHaveClass('chip-verified')
    expect(chip).not.toHaveClass('chip-recovered')
  })

  it('ignores the reviewed flag for a machine-verified field', () => {
    render(<StatusChip status="verified" reviewed />)
    expect(screen.getByText('Verified')).toBeInTheDocument()
  })
})
