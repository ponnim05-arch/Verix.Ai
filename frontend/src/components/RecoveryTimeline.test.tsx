import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { RecoveryEvent, Suggestion } from '../types'
import { RecoveryTimeline, SuggestionNote } from './RecoveryTimeline'

const ev = (over: Partial<RecoveryEvent>): RecoveryEvent => ({
  id: 'r0-gstin-1', run: 0, at: '2026-12-15T14:28:10Z', field: 'gstin', attempt: 1,
  original_value: '27AAPFU0939F1ZV', detected_error: 'OCR confidence 0.55 is below 0.85', error_category: 'low_confidence',
  diagnosis: 'The GSTIN was read, but the reader is not sure of it.', method: 'enhance_reocr',
  recovered_value: '27AAPFU0939F1ZV', confidence_before: 0.55, confidence_after: 0.77,
  validation_result: 'passed', outcome: 'recovered', ...over,
})

describe('RecoveryTimeline', () => {
  it('groups events by run and names the runs', () => {
    render(<RecoveryTimeline events={[ev({}), ev({ id: 'r1-gstin-1', run: 1, attempt: 1 }), ev({ id: 'r2-gstin-1', run: 2 })]} />)
    expect(screen.getAllByRole('heading', { level: 4 }).map((h) => h.textContent)).toEqual(['Initial processing', 'Retry 1', 'Retry 2'])
  })

  it('shows attempt, method, error category and diagnosis, values, confidence, validation, outcome and time', () => {
    render(<RecoveryTimeline events={[ev({ original_value: '27AAPFU0939F1ZV', recovered_value: '27AAPFU0939F12ZV', confidence_after: 0.44, validation_result: 'failed', outcome: 'unsuccessful' })]} />)
    const item = screen.getByRole('listitem', { name: /Attempt 1/ })
    expect(within(item).getByText('Attempt 1')).toBeInTheDocument()
    expect(within(item).getByText('Enhanced re-read')).toBeInTheDocument()
    expect(within(item).getByText('Low confidence')).toBeInTheDocument()
    expect(within(item).getByText(/the reader is not sure of it/)).toBeInTheDocument()
    expect(within(item).getByText('27AAPFU0939F1ZV')).toBeInTheDocument()
    expect(within(item).getByText('27AAPFU0939F12ZV')).toBeInTheDocument()
    expect(within(item).getByText('55% to 44%')).toBeInTheDocument()
    expect(within(item).getByText('Did not pass')).toBeInTheDocument()
    expect(within(item).getByText('Attempted but unsuccessful')).toBeInTheDocument()
    const time = item.querySelector('time')!
    expect(time).toHaveAttribute('datetime', '2026-12-15T14:28:10Z')
    expect(time.textContent).toMatch(/2026/)
  })

  it('uses the four outcome words from the specification', () => {
    const events = [
      ev({ id: 'a', outcome: 'recovered' }),
      ev({ id: 'b', outcome: 'unsuccessful', attempt: 2 }),
      ev({ id: 'c', outcome: 'awaiting_verification', attempt: 3 }),
      ev({ id: 'd', outcome: 'human_review_required', attempt: 4 }),
    ]
    render(<RecoveryTimeline events={events} />)
    for (const text of ['Recovery successful', 'Attempted but unsuccessful', 'Awaiting verification', 'Human review required']) {
      expect(screen.getByText(text)).toBeInTheDocument()
    }
  })

  it('never invents a value: missing readings and confidences are said so', () => {
    render(<RecoveryTimeline events={[ev({ original_value: null, recovered_value: null, confidence_before: null, confidence_after: null, validation_result: 'not_checked', outcome: 'human_review_required' })]} />)
    expect(screen.getAllByText('Not read').length).toBe(2)
    expect(screen.getByText('confidence not reported')).toBeInTheDocument()
    expect(screen.getByText('Not checked')).toBeInTheDocument()
  })

  it('says the diagnosis once when consecutive attempts share it', () => {
    render(<RecoveryTimeline events={[ev({ attempt: 1 }), ev({ id: 'x', attempt: 2, method: 'alt_ocr' })]} />)
    expect(screen.getAllByText(/the reader is not sure of it/)).toHaveLength(1)
  })

  it('names the field when asked to', () => {
    render(<RecoveryTimeline events={[ev({})]} showField />)
    expect(screen.getByText('GSTIN')).toBeInTheDocument()
  })

  it('renders nothing without events', () => {
    const { container } = render(<RecoveryTimeline events={[]} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('SuggestionNote', () => {
  const s: Suggestion = { value: '27AAPFU0939F1ZV', method: 'format_correction', validation: 'passed', basis: 'Swapped O for 0 at position 6; the check character then matches.', at: '2026-12-15T14:28:10Z' }
  it('shows the value, the basis and the validation, and says it is not verified', () => {
    render(<SuggestionNote suggestion={s} />)
    expect(screen.getByText('Machine suggestion — not verified')).toBeInTheDocument()
    expect(screen.getByText('27AAPFU0939F1ZV')).toBeInTheDocument()
    expect(screen.getByText(/Swapped O for 0/)).toBeInTheDocument()
    expect(screen.getByText('Suggestion value')).toBeInTheDocument()
    expect(screen.getByText('Validation: Passed')).toBeInTheDocument()
    expect(screen.getByText(/Only a person can accept it/)).toBeInTheDocument()
  })
  it('words not checked and failed', () => {
    const { rerender } = render(<SuggestionNote suggestion={{ ...s, validation: 'not_checked' }} />)
    expect(screen.getByText('Validation: Not checked')).toBeInTheDocument()
    rerender(<SuggestionNote suggestion={{ ...s, validation: 'failed' }} />)
    expect(screen.getByText('Validation: Did not pass')).toBeInTheDocument()
  })
})
