import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { RecoveryEvent } from '../types'
import { RecoveryTimeline } from './RecoveryTimeline'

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

  it('uses the outcome words of the contract', () => {
    const events = [
      ev({ id: 'a', outcome: 'recovered' }),
      ev({ id: 'b', outcome: 'unsuccessful', attempt: 2 }),
      ev({ id: 'c', outcome: 'skipped', attempt: 3 }),
    ]
    render(<RecoveryTimeline events={events} />)
    for (const text of ['Recovery successful', 'Attempted but unsuccessful', 'Skipped']) {
      expect(screen.getByText(text)).toBeInTheDocument()
    }
  })

  it('never invents a value: missing readings and confidences are said so', () => {
    render(<RecoveryTimeline events={[ev({ original_value: null, recovered_value: null, confidence_before: null, confidence_after: null, validation_result: 'not_checked', outcome: 'unsuccessful' })]} />)
    expect(screen.getAllByText('Not read').length).toBe(2)
    expect(screen.getByText('confidence not reported')).toBeInTheDocument()
    expect(screen.getByText('Not checked')).toBeInTheDocument()
  })

  it('says the diagnosis once when consecutive attempts share it', () => {
    render(<RecoveryTimeline events={[ev({ attempt: 1 }), ev({ id: 'x', attempt: 2, method: 'alt_ocr' })]} />)
    expect(screen.getAllByText(/the reader is not sure of it/)).toHaveLength(1)
  })

  it('says why an attempt did not work', () => {
    render(
      <RecoveryTimeline
        events={[
          ev({ id: 'a', outcome: 'unsuccessful', recovered_value: null, validation_result: 'not_checked' }),
          ev({ id: 'b', attempt: 2, outcome: 'unsuccessful', recovered_value: '25,00', validation_result: 'failed' }),
          ev({ id: 'c', attempt: 3, outcome: 'unsuccessful', recovered_value: '25,000', validation_result: 'not_checked' }),
          ev({ id: 'd', attempt: 4, outcome: 'skipped', recovered_value: null, validation_result: 'not_checked' }),
          ev({ id: 'e', attempt: 5, outcome: 'recovered', validation_result: 'passed' }),
        ]}
      />,
    )
    const why = screen.getAllByText(/^Why it did not work/).map((el) => el.parentElement!)
    expect(why).toHaveLength(4)
    expect(why[0]).toHaveTextContent('Nothing readable came out of this attempt.')
    expect(why[1]).toHaveTextContent('The new reading did not pass its check.')
    expect(why[2]).toHaveTextContent('The new reading could not be confirmed by any check.')
    expect(why[3]).toHaveTextContent('This method was not available or had already been tried.')
  })

  it('names the field when asked to', () => {
    render(<RecoveryTimeline events={[ev({})]} showField />)
    expect(screen.getByText('GSTIN')).toBeInTheDocument()
  })

  it('renders nothing without events', () => {
    const { container } = render(<RecoveryTimeline events={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('names a lookup and a calculation for what they are, and a skipped step as not run', () => {
    const events = [
      ev({ id: 'h', field: 'vendor_name', method: 'history', original_value: null, recovered_value: null, validation_result: 'not_checked', outcome: 'unsuccessful' }),
      ev({ id: 'd', field: 'total', attempt: 2, method: 'derive', original_value: null, recovered_value: '25,000.00', validation_result: 'not_checked', outcome: 'recovered' }),
      ev({ id: 'v', field: 'total', attempt: 3, method: 'vision_model', original_value: null, recovered_value: null, validation_result: 'not_checked', outcome: 'skipped' }),
    ]
    const { container } = render(<RecoveryTimeline events={events} />)
    expect(container.textContent).not.toMatch(/Filled from history/)
    const lookup = screen.getByRole('listitem', { name: /History lookup/ })
    expect(within(lookup).getByText('No match')).toBeInTheDocument()
    const calc = screen.getByRole('listitem', { name: /Calculation/ })
    expect(within(calc).getByText('Calculated')).toBeInTheDocument()
    expect(within(calc).queryByText('Read')).toBeNull()
    expect(within(calc).getByText('25,000.00')).toBeInTheDocument()
    const vision = screen.getByRole('listitem', { name: /Vision model/ })
    expect(within(vision).getByText('Not run')).toBeInTheDocument()
  })
})
