import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ribbonText } from '../lib/fields'
import { TrustRibbon } from './TrustRibbon'

describe('TrustRibbon', () => {
  it('has a text equivalent that names every count', () => {
    render(<TrustRibbon verified={4} recovered={1} needsReview={2} />)
    expect(screen.getByRole('img', { name: '4 verified, 1 recovered, 2 need review' })).toBeInTheDocument()
  })

  it('sizes the segments in proportion to their counts', () => {
    const { container } = render(<TrustRibbon verified={4} recovered={1} needsReview={2} />)
    const grow = (kind: string) =>
      Number(container.querySelector<HTMLElement>(`[data-segment="${kind}"]`)!.style.flexGrow)
    expect([grow('verified'), grow('recovered'), grow('needs-review')]).toEqual([4, 1, 2])
  })

  it('draws no segment for a zero count', () => {
    const { container } = render(<TrustRibbon verified={3} recovered={0} needsReview={0} />)
    expect(container.querySelector('[data-segment="recovered"]')).toBeNull()
    expect(container.querySelector('[data-segment="needs-review"]')).toBeNull()
  })

  it('marks reviewed fields with their own hatched segment, apart from the needs review count', () => {
    const { container } = render(<TrustRibbon verified={1} recovered={0} needsReview={1} reviewed={2} />)
    expect(container.querySelector('[data-segment="reviewed"]')).toHaveStyle({ flexGrow: '2' })
    expect(screen.getByRole('img')).toHaveAccessibleName('1 verified, 0 recovered, 1 needs review, 2 reviewed by you')
  })

  it('says so when there are no fields', () => {
    expect(ribbonText({ verified: 0, recovered: 0, needsReview: 0, reviewed: 0 })).toBe('No fields read')
    render(<TrustRibbon verified={0} recovered={0} needsReview={0} />)
    expect(screen.getByRole('img', { name: 'No fields read' })).toBeInTheDocument()
  })

  it('draws the new states as their own segments and names them', () => {
    const { container } = render(<TrustRibbon verified={1} pending={2} rejected={1} notProcessed={3} />)
    expect(container.querySelector('[data-segment="pending"]')).toHaveStyle({ flexGrow: '2' })
    expect(container.querySelector('[data-segment="rejected"]')).toBeInTheDocument()
    expect(container.querySelector('[data-segment="not-processed"]')).toHaveStyle({ flexGrow: '3' })
    expect(screen.getByRole('img')).toHaveAccessibleName('1 verified, 0 recovered, 2 pending verification, 0 need review, 1 rejected, 3 not processed')
  })
})
