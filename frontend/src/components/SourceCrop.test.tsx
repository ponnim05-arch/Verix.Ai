import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { cropRect } from '../lib/crop'
import { SourceCrop } from './SourceCrop'

describe('cropRect', () => {
  it('pads the box by 12 pixels', () => {
    expect(cropRect([100, 200, 300, 260], 1000, 2000)).toEqual({ x: 88, y: 188, w: 224, h: 84 })
  })

  it('stays inside the page', () => {
    expect(cropRect([2, 3, 990, 1995], 1000, 2000)).toEqual({ x: 0, y: 0, w: 1000, h: 2000 })
  })
})

it('gives the crop a text alternative that names the field and the document', () => {
  render(<SourceCrop imageUrl="/p.png" bbox={[1, 2, 3, 4]} description="Source region for Total in a.png" />)
  expect(screen.getByRole('img', { name: 'Source region for Total in a.png' })).toBeInTheDocument()
})
