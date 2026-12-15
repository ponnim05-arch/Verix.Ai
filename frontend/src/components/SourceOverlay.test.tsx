import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { SourceOverlay } from './SourceOverlay'

function loadImage(width: number, height: number) {
  const img = screen.getByAltText('Document page')
  Object.defineProperty(img, 'naturalWidth', { value: width })
  Object.defineProperty(img, 'naturalHeight', { value: height })
  fireEvent.load(img)
}

describe('SourceOverlay', () => {
  it('draws no box until the image size is known', () => {
    render(<SourceOverlay imageUrl="/p.png" bbox={[100, 200, 300, 260]} />)
    expect(screen.queryByTestId('source-box')).not.toBeInTheDocument()
  })

  it('places the box in percentages of the image size', () => {
    render(<SourceOverlay imageUrl="/p.png" bbox={[100, 200, 300, 260]} />)
    loadImage(1000, 2000)
    const box = screen.getByTestId('source-box')
    expect(box).toHaveStyle({ left: '10%', top: '10%', width: '20%', height: '3%' })
  })

  it('draws no box when the field has no source', () => {
    render(<SourceOverlay imageUrl="/p.png" bbox={null} />)
    loadImage(1000, 2000)
    expect(screen.queryByTestId('source-box')).not.toBeInTheDocument()
  })
})

it('names the box for assistive technology', () => {
  render(<SourceOverlay imageUrl="/p.png" bbox={[100, 200, 300, 260]} label="Total" />)
  loadImage(1000, 2000)
  expect(screen.getByRole('img', { name: 'Source region of Total' })).toBeInTheDocument()
})
