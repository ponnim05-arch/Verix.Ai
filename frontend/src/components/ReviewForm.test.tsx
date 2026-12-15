import { render, screen, waitFor } from '@testing-library/react'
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
    expect(onRemove).toHaveBeenCalledWith('total')
  })
})
