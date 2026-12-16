import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentResult } from '../types'
import { WorkspaceProvider } from '../workspace'
import { Shell } from '../components/Shell'
import { queueItems } from '../lib/queue'
import { ReviewQueuePage } from './ReviewQueuePage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), getDocument: vi.fn(), reviewField: vi.fn(), removeReview: vi.fn(),
}))

const review = { at: '2026-12-15T10:05:00Z', decision: 'confirmed' as const, value: 'Rs. 2,5O0' }
const docA: DocumentResult = {
  id: 'a', filename: 'a.png', rule_results: [],
  fields: [
    { field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'needs_review', source: { page: 1, bbox: [1, 2, 30, 40] } },
    { field: 'gstin', original_value: null, final_value: null, status: 'needs_review' },
    { field: 'date', original_value: 'x', final_value: 'x', status: 'verified' },
  ],
}
const docB: DocumentResult = {
  id: 'b', filename: 'b.png', rule_results: [],
  fields: [{ field: 'tax', original_value: '1', final_value: null, status: 'needs_review', review }],
}

describe('queueItems', () => {
  it('splits needs_review fields into waiting and reviewed, and ignores everything the machine verified', () => {
    const { pending, reviewed } = queueItems([docA, docB])
    expect(pending.map((i) => `${i.doc.id}/${i.field.field}`)).toEqual(['a/total', 'a/gstin'])
    expect(reviewed.map((i) => `${i.doc.id}/${i.field.field}`)).toEqual(['b/tax'])
  })
})

describe('review queue states', () => {
  it('names each waiting field by its state and shows a machine suggestion as not verified', async () => {
    const suggestion = { value: '27AAPFU0939F1ZV', method: 'format_correction' as const, validation: 'passed' as const, basis: 'b', at: 't' }
    const pendingDoc: DocumentResult = {
      id: 'p', filename: 'p.png', rule_results: [],
      fields: [
        { field: 'gstin', original_value: '27AAPFU0939F1ZW', final_value: null, status: 'needs_review', state: 'pending_verification', suggestion },
        { field: 'total', original_value: null, final_value: null, status: 'needs_review', state: 'needs_review', confidence: null },
      ],
    }
    vi.resetAllMocks()
    vi.mocked(api.listDocuments).mockResolvedValue([{ id: 'p', filename: 'p.png', created_at: '2026-12-15T09:00:00Z', verified: 0, recovered: 0, needs_review: 2 }])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 0, recovered: 0, needs_review: 2 })
    vi.mocked(api.getDocument).mockResolvedValue(pendingDoc)
    render(<WorkspaceProvider><Shell route={{ name: 'review' }}><ReviewQueuePage /></Shell></WorkspaceProvider>)
    expect(await screen.findByText('Recovered — Pending Verification')).toHaveClass('chip-pending')
    expect(screen.getByText('Needs Human Review', { selector: '.chip' })).toBeInTheDocument()
    expect(screen.getByText(/Machine suggestion \(not verified\)/)).toBeInTheDocument()
    expect(screen.getByText('27AAPFU0939F1ZV')).toBeInTheDocument()
    expect(screen.getByText('No confidence (not read)')).toBeInTheDocument()
  })
})

describe('ReviewQueuePage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(api.listDocuments).mockResolvedValue([
      { id: 'a', filename: 'a.png', created_at: '2026-12-15T09:00:00Z', verified: 1, recovered: 0, needs_review: 2 },
      { id: 'b', filename: 'b.png', created_at: '2026-12-14T09:00:00Z', verified: 0, recovered: 0, needs_review: 1 },
    ])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 2, verified: 1, recovered: 0, needs_review: 3 })
    vi.mocked(api.getDocument).mockImplementation(async (id) => (id === 'a' ? docA : docB))
  })

  const show = () => render(<WorkspaceProvider><Shell route={{ name: 'review' }}><ReviewQueuePage /></Shell></WorkspaceProvider>)

  it('lists unreviewed fields with their reading, counts them and shows the badge', async () => {
    show()
    expect(await screen.findByRole('button', { name: 'To review (2)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reviewed (1)' })).toBeInTheDocument()
    expect(screen.getByText('Could not read')).toBeInTheDocument()
    expect(screen.getAllByText('Rs. 2,5O0').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: 'Review queue, 2 fields to review' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Source region for Total in a.png' })).toBeInTheDocument()
  })

  it('moves a saved item to the Reviewed tab, keeps it unverified and focuses the next item', async () => {
    const saved: DocumentResult = { ...docA, fields: [{ ...docA.fields[0], review }, docA.fields[1], docA.fields[2]] }
    vi.mocked(api.reviewField).mockResolvedValue(saved)
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm reading' }))
    expect(api.reviewField).toHaveBeenCalledWith('a', 'total', { decision: 'confirmed', value: 'Rs. 2,5O0' })
    expect(await screen.findByRole('button', { name: 'To review (1)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reviewed (2)' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText(/enter the correct value/i)).toHaveFocus())
    await userEvent.click(screen.getByRole('button', { name: 'Reviewed (2)' }))
    expect(screen.getAllByText('Reviewed by you')).toHaveLength(2)
    expect(screen.queryByText('Verified')).not.toBeInTheDocument()
    expect(screen.getAllByText('Your value (not machine-verified)')).toHaveLength(2)
  })

  it('tells the reviewer when nothing waits', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, recovered: 0, needs_review: 0 })
    show()
    expect(await screen.findByText('Nothing is waiting for you')).toBeInTheDocument()
  })

  it('says when the queue was capped at 50 documents', async () => {
    const many = Array.from({ length: 51 }, (_, i) => ({ id: `d${i}`, filename: `f${i}.png`, created_at: `2026-12-15T09:${String(i).padStart(2, '0')}:00Z`, verified: 0, recovered: 0, needs_review: 1 }))
    vi.mocked(api.listDocuments).mockResolvedValue(many)
    vi.mocked(api.getStats).mockResolvedValue({ documents: 51, verified: 0, recovered: 0, needs_review: 51 })
    vi.mocked(api.getDocument).mockImplementation(async (id) => ({ id, filename: `${id}.png`, rule_results: [], fields: [{ field: 'total', original_value: null, final_value: null, status: 'needs_review' }] }))
    show()
    expect(await screen.findByText(/50 most recent documents/)).toBeInTheDocument()
    expect(api.getDocument).toHaveBeenCalledTimes(50)
  })
})
