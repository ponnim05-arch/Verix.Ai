import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ribbonText } from '../lib/fields'
import { TrustRibbon } from './TrustRibbon'

describe('TrustRibbon', () => {
  it('has a text equivalent that names every count', () => {
    render(<TrustRibbon verified={4} healed={1} filled={2} notRecoverable={1} />)
    expect(screen.getByRole('img', { name: '4 verified, 1 auto-healed, 2 filled, 1 not recoverable' })).toBeInTheDocument()
  })

  it('sizes the segments in proportion to their counts', () => {
    const { container } = render(<TrustRibbon verified={4} healed={1} filled={2} notRecoverable={3} />)
    const grow = (kind: string) =>
      Number(container.querySelector<HTMLElement>(`[data-segment="${kind}"]`)!.style.flexGrow)
    expect([grow('verified'), grow('healed'), grow('filled'), grow('unrecovered')]).toEqual([4, 1, 2, 3])
  })

  it('draws no segment for a zero count', () => {
    const { container } = render(<TrustRibbon verified={3} />)
    expect(container.querySelector('[data-segment="healed"]')).toBeNull()
    expect(container.querySelector('[data-segment="filled"]')).toBeNull()
    expect(container.querySelector('[data-segment="unrecovered"]')).toBeNull()
  })

  it('says so when there are no fields', () => {
    expect(ribbonText({})).toBe('No fields read')
    render(<TrustRibbon />)
    expect(screen.getByRole('img', { name: 'No fields read' })).toBeInTheDocument()
  })
})
