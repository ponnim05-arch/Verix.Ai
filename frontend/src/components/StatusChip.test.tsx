import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FieldRecord } from '../types'
import { StatusChip } from './StatusChip'

const field = (status: FieldRecord['status']): FieldRecord => ({ field: 'total', original_value: '1', final_value: null, status })

describe('StatusChip', () => {
  it('shows verified in the verified colour', () => {
    render(<StatusChip field={field('verified')} />)
    expect(screen.getByText('Verified')).toHaveClass('chip-verified')
  })

  it('shows an auto-healed field in the tide colour, never the verified green', () => {
    render(<StatusChip field={field('healed')} />)
    const chip = screen.getByText('Auto-healed')
    expect(chip).toHaveClass('chip-healed')
    expect(chip).not.toHaveClass('chip-verified')
  })

  it.each([
    ['derived', 'Derived (calculated)'],
    ['from_history', 'Filled from history'],
  ] as const)('shows a %s value as filled in amber, never green', (status, label) => {
    render(<StatusChip field={field(status)} />)
    const chip = screen.getByText(label)
    expect(chip).toHaveClass('chip-filled')
    expect(chip).not.toHaveClass('chip-verified')
    expect(chip).not.toHaveClass('chip-healed')
  })

  it('shows a not recoverable field as failed', () => {
    render(<StatusChip field={field('not_recoverable')} />)
    expect(screen.getByText('Not recoverable')).toHaveClass('chip-failed')
  })
})
