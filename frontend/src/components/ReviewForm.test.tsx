import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { FieldRecord } from '../types'
import { FieldTable } from './FieldTable'
import { ReviewedNote, ReviewForm } from './ReviewForm'

const unread: FieldRecord = { field: 'total', original_value: null, final_value: null, status: 'needs_review' }
const blurred: FieldRecord = { ...unread, original_value: 'Rs. 2,5O0.00' }

describe('ReviewForm', () => {
  it('offers to confirm a reading only when something was read', () => {
    const { rerender } = render(<ReviewForm field={unread} onSave={vi.fn()} />)
    expect(screen.queryByRole('button', { name: /confirm reading/i })).not.toBeInTheDocument()
    expect(screen.getByLabelText(/enter the correct value/i)).toBeInTheDocument()
    rerender(<ReviewForm field={blurred} onSave={vi.fn()} />)
    expect(screen.getByRole('button', { name: /confirm reading/i })).toBeInTheDocument()
  })

  it('confirms with exactly the original reading', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(<ReviewForm field={blurred} onSave={onSave} />)
    await userEvent.click(screen.getByRole('button', { name: /confirm reading/i }))
    expect(onSave).toHaveBeenCalledWith({ decision: 'confirmed', value: 'Rs. 2,5O0.00' })
  })

  it('sends a corrected value, with the note, when Enter is pressed', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(<ReviewForm field={blurred} onSave={onSave} />)
    await userEvent.type(screen.getByLabelText(/note/i), 'checked the paper copy')
    await userEvent.type(screen.getByLabelText(/enter the correct value/i), '25,000.00{Enter}')
    expect(onSave).toHaveBeenCalledWith({ decision: 'corrected', value: '25,000.00', note: 'checked the paper copy' })
  })

  it('does not send an empty correction', async () => {
    const onSave = vi.fn()
    render(<ReviewForm field={blurred} onSave={onSave} />)
    expect(screen.getByRole('button', { name: /save value/i })).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/enter the correct value/i), '   {Enter}')
    expect(onSave).not.toHaveBeenCalled()
  })

  it('shows the server message verbatim when saving fails', async () => {
    const onSave = vi.fn().mockRejectedValue(new Error('The value must be 1 to 200 printable characters.'))
    render(<ReviewForm field={blurred} onSave={onSave} />)
    await userEvent.click(screen.getByRole('button', { name: /confirm reading/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The value must be 1 to 200 printable characters.')
  })

  it('locks the buttons while a save is in flight', async () => {
    let finish: () => void = () => {}
    const onSave = vi.fn().mockReturnValue(new Promise<void>((resolve) => (finish = resolve)))
    render(<ReviewForm field={blurred} onSave={onSave} />)
    await userEvent.click(screen.getByRole('button', { name: /confirm reading/i }))
    expect(screen.getByRole('button', { name: /confirm reading/i })).toBeDisabled()
    finish()
    await waitFor(() => expect(screen.getByRole('button', { name: /confirm reading/i })).toBeEnabled())
  })
})

describe('a reviewed field', () => {
  const reviewed: FieldRecord = {
    ...blurred,
    review: { at: '2026-12-15T10:00:00Z', decision: 'corrected', value: '25,000.00', note: 'paper copy' },
  }

  it('shows the person\'s value apart from the machine reading, labelled as not machine-verified', () => {
    render(<ReviewedNote field={reviewed} onRemove={vi.fn()} />)
    expect(screen.getByText('Your value (not machine-verified)')).toBeInTheDocument()
    expect(screen.getByText('25,000.00')).toBeInTheDocument()
    expect(screen.getByText('paper copy')).toBeInTheDocument()
  })

  it('stays indigo, never green, in the field list, and offers to remove the review', async () => {
    const onRemove = vi.fn().mockResolvedValue(undefined)
    render(<FieldTable fields={[reviewed]} onRemoveReview={onRemove} />)
    const chip = screen.getByText('Reviewed by you')
    expect(chip).toHaveClass('chip-reviewed')
    expect(chip.className).not.toMatch(/verified|recovered/)
    expect(screen.queryByText('Verified')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /confirm reading/i })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /remove review/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Remove my review' }))
    expect(onRemove).toHaveBeenCalledWith('total')
  })
})

describe('a field with a machine suggestion', () => {
  const suggested: FieldRecord = {
    field: 'gstin', original_value: '27AAPFU0939F1Z5', final_value: null, status: 'needs_review', state: 'pending_verification',
    suggestion: { value: '27AAPFU0939F1ZV', method: 'format_correction', validation: 'passed', basis: 'O and 0 swapped', at: '2026-12-15T10:00:00Z' },
  }

  it('offers Accept suggestion and Reject next to the suggestion, and says accepting is your approval', () => {
    render(<ReviewForm field={suggested} onSave={vi.fn()} />)
    expect(screen.getByText('27AAPFU0939F1ZV')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Accept suggestion' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeInTheDocument()
    expect(screen.getByText(/records your approval/i)).toBeInTheDocument()
    expect(screen.getByText(/not machine verification/i)).toBeInTheDocument()
  })

  it('accepts with exactly the suggested value, and the note', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(<ReviewForm field={suggested} onSave={onSave} />)
    await userEvent.type(screen.getByLabelText(/note/i), 'matches the stamp')
    await userEvent.click(screen.getByRole('button', { name: 'Accept suggestion' }))
    expect(onSave).toHaveBeenCalledWith({ decision: 'accepted_suggestion', value: '27AAPFU0939F1ZV', note: 'matches the stamp' })
  })

  it('rejects without sending a value', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined)
    render(<ReviewForm field={suggested} onSave={onSave} />)
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(onSave).toHaveBeenCalledWith({ decision: 'rejected' })
  })

  it('keeps the manual form, and shows no accept or reject for a field without a suggestion', () => {
    const { rerender } = render(<ReviewForm field={suggested} onSave={vi.fn()} />)
    expect(screen.getByLabelText(/enter the correct value/i)).toBeInTheDocument()
    rerender(<ReviewForm field={blurred} onSave={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'Accept suggestion' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reject' })).not.toBeInTheDocument()
  })

  it('locks every button while a save is in flight', async () => {
    let finish: () => void = () => {}
    const onSave = vi.fn().mockReturnValue(new Promise<void>((resolve) => (finish = resolve)))
    render(<ReviewForm field={suggested} onSave={onSave} />)
    await userEvent.click(screen.getByRole('button', { name: 'Accept suggestion' }))
    expect(screen.getByRole('button', { name: 'Reject' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Accept suggestion' })).toBeDisabled()
    finish()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reject' })).toBeEnabled())
  })
})

describe('what a saved review says', () => {
  const base: FieldRecord = { field: 'gstin', original_value: '27AAPFU0939F1Z5', final_value: null, status: 'needs_review', state: 'human_reviewed' }
  const review = (over: Partial<NonNullable<FieldRecord['review']>>): FieldRecord => ({
    ...base, review: { at: '2026-12-15T10:00:00Z', decision: 'corrected', value: '27AAPFU0939F1ZV', previous_value: '27AAPFU0939F1Z5', validation: 'passed', ...over },
  })

  it('shows the previous machine value and the result of the checks on your value, still not machine-verified', () => {
    render(<ReviewedNote field={review({})} />)
    expect(screen.getByText('Your value (not machine-verified)')).toBeInTheDocument()
    expect(screen.getByText('Machine reading was')).toBeInTheDocument()
    expect(screen.getByText('27AAPFU0939F1Z5')).toBeInTheDocument()
    expect(screen.getByText('Your value passes the checks — still not machine-verified')).toBeInTheDocument()
  })

  it('says when your value fails the checks, or when none could test it', () => {
    const { rerender } = render(<ReviewedNote field={review({ validation: 'failed' })} />)
    expect(screen.getByText('Your value fails the checks — still not machine-verified')).toBeInTheDocument()
    rerender(<ReviewedNote field={review({ validation: 'not_checked' })} />)
    expect(screen.getByText('No check could test your value — still not machine-verified')).toBeInTheDocument()
  })

  it('words an accepted suggestion as your approval', () => {
    render(<ReviewedNote field={review({ decision: 'accepted_suggestion' })} />)
    expect(screen.getByText(/You accepted the machine suggestion/)).toBeInTheDocument()
    expect(screen.getByText(/your approval, not machine verification/i)).toBeInTheDocument()
  })

  it('shows a rejection as Rejected by you, with the rejected reading and not as something you typed', () => {
    render(<ReviewedNote field={review({ decision: 'rejected', value: '27AAPFU0939F1ZV', validation: 'not_checked' })} />)
    expect(screen.getByText('Rejected by you')).toBeInTheDocument()
    expect(screen.getByText('Rejected reading')).toBeInTheDocument()
    expect(screen.getByText('27AAPFU0939F1ZV')).toBeInTheDocument()
    expect(screen.queryByText('Your value (not machine-verified)')).not.toBeInTheDocument()
    expect(screen.queryByText(/still not machine-verified/)).not.toBeInTheDocument()
  })

  it('asks before removing a review', async () => {
    const onRemove = vi.fn().mockResolvedValue(undefined)
    render(<ReviewedNote field={review({})} onRemove={onRemove} />)
    await userEvent.click(screen.getByRole('button', { name: /remove review/i }))
    expect(onRemove).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Remove my review' }))
    await waitFor(() => expect(onRemove).toHaveBeenCalled())
  })
})

describe('Human review history', () => {
  const events = [
    { at: '2026-12-15T10:00:00Z', kind: 'review' as const, field: 'gstin', message: 'Review corrected for gstin: A -> B (validation passed)' },
    { at: '2026-12-15T10:05:00Z', kind: 'review' as const, field: 'gstin', message: 'Review removed for gstin (was corrected)' },
    { at: '2026-12-15T10:06:00Z', kind: 'review' as const, field: 'total', message: 'Review confirmed for total: x -> x (validation passed)' },
    { at: '2026-12-15T10:07:00Z', kind: 'rule' as const, field: 'gstin', message: 'GSTIN passed' },
  ]
  const open: FieldRecord = { field: 'gstin', original_value: 'A', final_value: null, status: 'needs_review' }

  it('lists the review events of that field only, with timestamps, even after the review was removed', () => {
    render(<FieldTable fields={[open]} reviewEvents={events} />)
    const history = screen.getByRole('region', { name: 'Human review history' })
    const items = within(history).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Review corrected for gstin: A -> B (validation passed)')
    expect(items[1]).toHaveTextContent('Review removed for gstin (was corrected)')
    expect(within(items[0]).getByText(/Dec/).tagName).toBe('TIME')
  })

  it('shows nothing when the field has no review events', () => {
    render(<FieldTable fields={[{ ...open, field: 'date' }]} reviewEvents={events} />)
    expect(screen.queryByRole('region', { name: 'Human review history' })).not.toBeInTheDocument()
  })
})
