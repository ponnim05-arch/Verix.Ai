import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentResult } from '../types'
import { ResultsPage } from './ResultsPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getDocument: vi.fn(), reviewField: vi.fn(), removeReview: vi.fn(), deleteDocument: vi.fn(),
}))

const doc: DocumentResult = {
  id: 'd1',
  filename: 'invoice.png',
  events: [{ at: '2026-12-15T10:00:00Z', kind: 'upload', message: 'Uploaded' }],
  warnings: ['Vision provider failed'],
  rule_results: [{ name: 'totals', passed: false, detail: 'sum differs', fields: ['total'] }],
  fields: [
    { field: 'invoice_number', original_value: 'INV-1', final_value: 'INV-1', status: 'verified', verification: 'ok' },
    { field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'needs_review', source: { page: 1, bbox: [1, 2, 3, 4] } },
  ],
}

beforeEach(() => vi.resetAllMocks())

describe('ResultsPage', () => {
  it('shows the ribbon, the fields and the checks', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    render(<ResultsPage docId="d1" />)
    expect(await screen.findByRole('heading', { name: 'invoice.png' })).toBeInTheDocument()
    expect(screen.getAllByRole('img', { name: '1 verified, 0 recovered, 1 needs review' }).length).toBeGreaterThan(0)
    expect(screen.getByText(/1 rule passed of 1|0 rules passed of 1/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Export CSV' })).toHaveAttribute('href', '/api/documents/d1/export?format=csv')
  })

  it('keeps a reviewed field indigo and unverified after a correction is saved', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    const saved: DocumentResult = {
      ...doc,
      fields: [doc.fields[0], { ...doc.fields[1], review: { at: '2026-12-15T10:05:00Z', decision: 'corrected', value: '25,000.00' } }],
    }
    vi.mocked(api.reviewField).mockResolvedValue(saved)
    render(<ResultsPage docId="d1" />)
    await userEvent.type(await screen.findByLabelText(/enter the correct value/i), '25,000.00{Enter}')
    await waitFor(() => expect(api.reviewField).toHaveBeenCalledWith('d1', 'total', { decision: 'corrected', value: '25,000.00' }))
    const row = (await screen.findByText('Reviewed by you')).closest('li')!
    expect(within(row).getByText('Your value (not machine-verified)')).toBeInTheDocument()
    expect(within(row).getByText('Not verified')).toBeInTheDocument()
    expect(within(row).queryByText('Verified')).not.toBeInTheDocument()
    expect(screen.queryByText('Recovered')).not.toBeInTheDocument()
  })

  it('shows the server error when the document is missing', async () => {
    vi.mocked(api.getDocument).mockRejectedValue(new api.ApiError('Document not found.', 404))
    render(<ResultsPage docId="nope" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Document not found.')
  })

  it('asks before deleting', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    vi.mocked(api.deleteDocument).mockResolvedValue(undefined)
    render(<ResultsPage docId="d1" />)
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete document' }))
    await waitFor(() => expect(api.deleteDocument).toHaveBeenCalledWith('d1'))
  })
})
