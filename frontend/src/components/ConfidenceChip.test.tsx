import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Confidence, FieldRecord } from '../types'
import { ConfidenceChip, ConfidenceSignals } from './ConfidenceChip'

const conf = (over: Partial<Confidence> = {}): Confidence => ({
  score: 0.86, level: 'high', estimated: true, method: 'weighted mean',
  signals: [
    { name: 'ocr', value: 0.96, note: 'OCR word confidence 0.96' },
    { name: 'rules', value: null, note: 'no rule covers this field' },
  ],
  ...over,
})
const field = (over: Partial<FieldRecord> = {}): FieldRecord => ({ field: 'total', original_value: '1', final_value: '1', status: 'verified', ...over })

describe('ConfidenceChip', () => {
  it('shows the percentage, the level in words and that it is an estimate', () => {
    render(<ConfidenceChip field={field({ confidence: conf() })} />)
    const chip = screen.getByText('86%').closest('.conf')!
    expect(chip).toHaveTextContent('86% High')
    expect(chip).toHaveTextContent('estimate')
    expect(chip).toHaveClass('conf-high')
  })

  it('never carries the verified colour classes, so confidence is not read as status', () => {
    render(<ConfidenceChip field={field({ confidence: conf() })} />)
    const chip = screen.getByText('86%').closest('.conf')!
    expect(chip.className).not.toMatch(/chip-verified|chip-recovered/)
  })

  it('uses words and an icon for each level, not colour alone', () => {
    const { rerender, container } = render(<ConfidenceChip field={field({ confidence: conf({ score: 0.7, level: 'medium' }) })} />)
    expect(screen.getByText('70%').closest('.conf')).toHaveTextContent('Medium')
    expect(container.querySelector('svg')).not.toBeNull()
    rerender(<ConfidenceChip field={field({ confidence: conf({ score: 0.42, level: 'low' }) })} />)
    expect(screen.getByText('42%').closest('.conf')).toHaveTextContent('Low')
    expect(screen.getByText('42%').closest('.conf')).toHaveClass('conf-low')
  })

  it('explains the signals and says it is not the verification status', () => {
    render(<ConfidenceChip field={field({ confidence: conf() })} />)
    const chip = screen.getByText('86%').closest('.conf')!
    const title = chip.getAttribute('title')!
    expect(title).toContain('This is an estimate from OCR confidence, rule outcome and agreement between readings. It is not the same as verification status.')
    expect(title).toContain('OCR confidence: 0.96')
    expect(title).toContain('no rule covers this field')
  })

  it('says there is no confidence when nothing was read', () => {
    render(<ConfidenceChip field={field({ confidence: null, original_value: null, final_value: null, status: 'not_recoverable' })} />)
    expect(screen.getByText('No confidence (not read)')).toHaveClass('conf-none')
  })

  it('does not claim "not read" when a value was read but no estimate came with it', () => {
    render(<ConfidenceChip field={field({ confidence: undefined })} />)
    expect(screen.getByText('No confidence estimate')).toBeInTheDocument()
  })
})

describe('ConfidenceSignals', () => {
  it('lists every signal with its value or "no value"', () => {
    render(<ConfidenceSignals confidence={conf()} />)
    expect(screen.getByText('OCR word confidence 0.96')).toBeInTheDocument()
    expect(screen.getByText('no value')).toBeInTheDocument()
    expect(screen.getByText('no rule covers this field')).toBeInTheDocument()
    expect(screen.getByText(/It is not the same as verification status/)).toBeInTheDocument()
  })
})
