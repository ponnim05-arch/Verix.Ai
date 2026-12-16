import { fireEvent, render, screen } from '@testing-library/react'
import { vi } from 'vitest'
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

describe('SourceOverlay selection', () => {
  const regions = [
    { field: 'subtotal', label: 'Subtotal', bbox: [100, 200, 300, 260] },
    { field: 'total', label: 'Total', bbox: [100, 400, 500, 460] },
    { field: 'tax', label: 'GST', bbox: [100, 300, 200, 330] },
  ]

  it('lets a click on another field region select that field, and highlights only the selected one', () => {
    const onSelect = vi.fn()
    render(<SourceOverlay imageUrl="/p.png" bbox={[100, 200, 300, 260]} label="Subtotal" regions={regions} selected="subtotal" onSelect={onSelect} />)
    loadImage(1000, 2000)
    expect(screen.getAllByTestId('source-box')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Select Subtotal' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Select Total' }))
    expect(onSelect).toHaveBeenCalledWith('total')
  })

  it('highlights nothing when the selected field has no source, and never falls back to another region', () => {
    render(<SourceOverlay imageUrl="/p.png" bbox={null} regions={regions} selected="invoice_number" onSelect={() => {}} />)
    loadImage(1000, 2000)
    expect(screen.queryByTestId('source-box')).not.toBeInTheDocument()
  })

  it('stacks small regions above large ones so the small one can be clicked', () => {
    render(<SourceOverlay imageUrl="/p.png" bbox={null} regions={regions} onSelect={() => {}} />)
    loadImage(1000, 2000)
    const names = screen.getAllByRole('button').map((b) => b.getAttribute('aria-label'))
    expect(names).toEqual(['Select Total', 'Select Subtotal', 'Select GST'])
  })

  it('adds no click targets when no handler is given', () => {
    render(<SourceOverlay imageUrl="/p.png" bbox={[100, 200, 300, 260]} regions={regions} selected="subtotal" />)
    loadImage(1000, 2000)
    expect(screen.queryAllByRole('button')).toHaveLength(0)
  })
})
