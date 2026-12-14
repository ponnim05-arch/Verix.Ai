import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { StatusChip } from './StatusChip'

describe('StatusChip', () => {
  it('shows verified as a green chip', () => {
    render(<StatusChip status="verified" />)
    expect(screen.getByText('Verified')).toHaveClass('chip-green')
  })

  it('shows recovered fields as green, labelled Recovered', () => {
    render(<StatusChip status="recovered_verified" />)
    expect(screen.getByText('Recovered')).toHaveClass('chip-green')
  })

  it('shows needs_review as an amber chip', () => {
    render(<StatusChip status="needs_review" />)
    expect(screen.getByText('Needs review')).toHaveClass('chip-amber')
  })
})
