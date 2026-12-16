import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
    expect(screen.getByRole('link', { name: 'Export PDF' })).toHaveAttribute('href', '/api/documents/d1/export?format=pdf')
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
    const chips = await screen.findAllByText('Reviewed by you', { selector: '.chip' })
    const row = chips.map((c) => c.closest('li')).find(Boolean)!
    expect(within(row).getByText('Your value (not machine-verified)')).toBeInTheDocument()
    expect(within(row).getByText('Not verified')).toBeInTheDocument()
    expect(within(row).queryByText('Verified')).not.toBeInTheDocument()
    expect(screen.queryAllByText(/^Recovered/, { selector: '.chip' })).toHaveLength(0)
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

describe('ResultsPage evidence, summary and checks', () => {
  const rich: DocumentResult = {
    id: 'd2',
    filename: 'blurred.png',
    outcome: 'needs_review',
    summary: { fields: 3, verified: 1, recovered: 0, pending_verification: 1, needs_review: 1, human_reviewed: 0, rejected: 0, not_processed: 0, validations_failed: 1, recovery_attempts: 2 },
    rule_results: [],
    validations: [
      { rule: 'date', label: 'Date check', status: 'passed', severity: 'error', fields: ['date'], actual: { date: '14/03/2025' }, expected: 'a real date', reason: 'valid', suggestion: 'No action needed.', attempted: [] },
      { rule: 'totals', label: 'Totals check', status: 'failed', severity: 'error', fields: ['total'], actual: { total: null }, expected: 'subtotal + tax equals total', reason: 'Cannot be checked: total could not be read.', suggestion: 'Retry recovery.', attempted: ['enhance_reocr'] },
    ],
    recovery_events: [
      { id: 'r0-total-1', run: 0, at: '2026-12-15T14:28:10Z', field: 'total', attempt: 1, original_value: null, detected_error: 'No legible text was read for the total', error_category: 'unreadable_region', diagnosis: 'The region may be blurred.', method: 'enhance_reocr', recovered_value: null, confidence_before: null, confidence_after: null, validation_result: 'not_checked', outcome: 'human_review_required' },
    ],
    fields: [
      { field: 'date', original_value: '14/03/2025', final_value: '14/03/2025', status: 'verified', state: 'verified', source: { page: 1, bbox: [100, 100, 300, 140] } },
      { field: 'tax', original_value: 'Rs. 3,814.00', final_value: null, status: 'needs_review', state: 'pending_verification', source: { page: 1, bbox: [100, 300, 300, 340] }, suggestion: { value: 'Rs. 3,814.00', method: 'arithmetic', validation: 'not_checked', basis: 'b', at: 't' } },
      { field: 'total', original_value: null, final_value: null, status: 'needs_review', state: 'needs_review' },
    ],
  }

  function loadPage() {
    const img = screen.getByAltText('Document page')
    Object.defineProperty(img, 'naturalWidth', { value: 1000 })
    Object.defineProperty(img, 'naturalHeight', { value: 2000 })
    fireEvent.load(img)
  }

  it('shows the document summary and the overall outcome from the server', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<ResultsPage docId="d2" />)
    const strip = await screen.findByRole('region', { name: 'Document summary' })
    expect(within(strip).getByText('Needs Human Review', { selector: '.chip' })).toBeInTheDocument()
    expect(within(strip).getByText('Fields', { selector: 'dt' }).nextElementSibling).toHaveTextContent('3')
    expect(within(strip).getByText('Recovered — Pending Verification', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
    expect(within(strip).getByText('Checks failed', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
    expect(within(strip).getByText('Recovery attempts', { selector: 'dt' }).nextElementSibling).toHaveTextContent('2')
  })

  it('starts on the first field that needs a person and shows its evidence, then follows a click on another row', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<ResultsPage docId="d2" />)
    expect(await screen.findByRole('heading', { name: 'Evidence for GST' })).toBeInTheDocument()
    expect(screen.getByText('Only page 1 of a document is read')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Date' }))
    expect(screen.getByRole('heading', { name: 'Evidence for Date' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Date' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('highlights the selected field on the page and moves the selection when another region is clicked', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<ResultsPage docId="d2" />)
    await screen.findByRole('heading', { name: 'Evidence for GST' })
    loadPage()
    expect(screen.getByRole('img', { name: 'Source region of GST' })).toHaveStyle({ left: '10%', top: '15%' })
    await userEvent.click(screen.getByRole('button', { name: 'Select Date' }))
    expect(screen.getByRole('heading', { name: 'Evidence for Date' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Source region of Date' })).toHaveStyle({ top: '5%' })
    expect(screen.queryByRole('img', { name: 'Source region of GST' })).not.toBeInTheDocument()
  })

  it('shows no region, and no other field\'s region, for a field with no source', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<ResultsPage docId="d2" />)
    await screen.findByRole('heading', { name: 'Evidence for GST' })
    loadPage()
    await userEvent.click(screen.getByRole('button', { name: 'Total' }))
    expect(screen.getByText('No source region was found for this field')).toBeInTheDocument()
    expect(screen.queryByTestId('source-box')).not.toBeInTheDocument()
  })

  it('lists the validation checks with the failed one first and open', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<ResultsPage docId="d2" />)
    const section = await screen.findByRole('region', { name: 'Validation checks' })
    const headings = within(section).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(['Totals check', 'Date check'])
    expect(within(section).getByText('Cannot be checked: total could not be read.')).toBeVisible()
    expect(within(section).getByText('Recovery attempted: Enhanced re-read')).toBeInTheDocument()
  })

  it('falls back to the plain rule list for a document with no validations', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    render(<ResultsPage docId="d1" />)
    expect(await screen.findByText(/rule passed of 1|rules passed of 1/)).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Validation checks' })).not.toBeInTheDocument()
  })

  it('derives a summary for an older document that has none', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    render(<ResultsPage docId="d1" />)
    const strip = await screen.findByRole('region', { name: 'Document summary' })
    expect(within(strip).getByText('Verified', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
    expect(within(strip).getByText('Needs Human Review', { selector: '.chip' })).toBeInTheDocument()
  })
})
