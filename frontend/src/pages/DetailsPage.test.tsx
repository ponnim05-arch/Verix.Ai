import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentResult } from '../types'
import { DetailsPage } from './DetailsPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getDocument: vi.fn(), deleteDocument: vi.fn(), getAuthenticity: vi.fn(() => new Promise(() => {})),
}))

const doc: DocumentResult = {
  id: 'd1',
  filename: 'invoice.png',
  events: [{ at: '2026-12-15T10:00:00Z', kind: 'upload', message: 'Uploaded' }],
  warnings: ['Vision provider failed'],
  rule_results: [{ name: 'totals', passed: false, detail: 'sum differs', fields: ['total'] }],
  fields: [
    { field: 'invoice_number', original_value: 'INV-1', final_value: 'INV-1', status: 'verified', checks_passed: ['ok'] },
    { field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'not_recoverable', source: { page: 1, bbox: [1, 2, 3, 4] } },
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getAuthenticity).mockReturnValue(new Promise(() => {})) // has its own tests
})

describe('DetailsPage', () => {
  it('shows the ribbon, the fields and the checks', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    render(<DetailsPage docId="d1" />)
    expect(await screen.findByRole('heading', { name: 'invoice.png' })).toBeInTheDocument()
    expect(screen.getAllByRole('img', { name: '1 verified, 0 auto-healed, 0 filled, 1 not recoverable' }).length).toBeGreaterThan(0)
    expect(screen.getByText(/1 rule passed of 1|0 rules passed of 1/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Export CSV' })).toHaveAttribute('href', '/api/documents/d1/export?format=csv')
    expect(screen.getByRole('link', { name: 'Export PDF' })).toHaveAttribute('href', '/api/documents/d1/export?format=pdf')
  })

  it('shows the server error when the document is missing', async () => {
    vi.mocked(api.getDocument).mockRejectedValue(new api.ApiError('Document not found.', 404))
    render(<DetailsPage docId="nope" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Document not found.')
  })

  it('asks before deleting', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    vi.mocked(api.deleteDocument).mockResolvedValue(undefined)
    render(<DetailsPage docId="d1" />)
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete document' }))
    await waitFor(() => expect(api.deleteDocument).toHaveBeenCalledWith('d1'))
  })
})

describe('DetailsPage evidence, summary and checks', () => {
  const rich: DocumentResult = {
    id: 'd2',
    filename: 'blurred.png',
    outcome: 'partial',
    summary: { fields: 3, verified: 1, healed: 0, derived: 1, from_history: 0, not_recoverable: 1, validations_failed: 1, attempts: 2 },
    rule_results: [],
    validations: [
      { rule: 'date', label: 'Date check', status: 'passed', severity: 'error', fields: ['date'], actual: { date: '14/03/2025' }, expected: 'a real date', reason: 'valid', suggestion: 'The check passed, so the agent did nothing further.', attempted: [] },
      { rule: 'totals', label: 'Totals check', status: 'failed', severity: 'error', fields: ['total'], actual: { total: null }, expected: 'subtotal + tax equals total', reason: 'Cannot be checked: total could not be read.', suggestion: 'Retry recovery.', attempted: ['enhance_reocr'] },
    ],
    recovery_events: [
      { id: 'r0-total-1', run: 0, at: '2026-12-15T14:28:10Z', field: 'total', attempt: 1, original_value: null, detected_error: 'No legible text was read for the total', error_category: 'unreadable_region', diagnosis: 'The region may be blurred.', method: 'enhance_reocr', recovered_value: null, confidence_before: null, confidence_after: null, validation_result: 'not_checked', outcome: 'unsuccessful' },
    ],
    fields: [
      { field: 'date', original_value: '14/03/2025', final_value: '14/03/2025', status: 'verified', source: { page: 1, bbox: [100, 100, 300, 140] } },
      { field: 'tax', original_value: 'Rs. 3,814.00', final_value: null, status: 'not_recoverable', reason: 'Awaiting healing', source: { page: 1, bbox: [100, 300, 300, 340] } },
      { field: 'total', original_value: null, final_value: null, status: 'not_recoverable' },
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
    render(<DetailsPage docId="d2" />)
    const strip = await screen.findByRole('region', { name: 'Document summary' })
    expect(within(strip).getByText('Partial', { selector: '.chip' })).toBeInTheDocument()
    expect(within(strip).getByText('Fields', { selector: 'dt' }).nextElementSibling).toHaveTextContent('3')
    expect(within(strip).getByText('Derived', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
    expect(within(strip).getByText('Checks failed', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
    expect(within(strip).getByText('Recovery attempts', { selector: 'dt' }).nextElementSibling).toHaveTextContent('2')
  })

  it('starts on the first field that is not recoverable and shows its evidence, then follows a click on another row', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<DetailsPage docId="d2" />)
    expect(await screen.findByRole('heading', { name: 'Evidence for GST' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Date' }))
    expect(screen.getByRole('heading', { name: 'Evidence for Date' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Date' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('highlights the selected field on the page and moves the selection when another region is clicked', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<DetailsPage docId="d2" />)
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
    render(<DetailsPage docId="d2" />)
    await screen.findByRole('heading', { name: 'Evidence for GST' })
    loadPage()
    await userEvent.click(screen.getByRole('button', { name: 'Total' }))
    expect(screen.getByText('No source region was found for this field')).toBeInTheDocument()
    expect(screen.queryByTestId('source-box')).not.toBeInTheDocument()
  })

  it('lists the validation checks with the failed one first and open', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(rich)
    render(<DetailsPage docId="d2" />)
    const section = await screen.findByRole('region', { name: 'Validation checks' })
    const headings = within(section).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(['Totals check', 'Date check'])
    expect(within(section).getByText('Cannot be checked: total could not be read.')).toBeVisible()
    expect(within(section).getByText('Tried: Enhanced re-read')).toBeInTheDocument()
  })

  it('falls back to the plain rule list for a document with no validations', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    render(<DetailsPage docId="d1" />)
    expect(await screen.findByText(/rule passed of 1|rules passed of 1/)).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Validation checks' })).not.toBeInTheDocument()
  })

  it('derives a summary for an older document that has none', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    render(<DetailsPage docId="d1" />)
    const strip = await screen.findByRole('region', { name: 'Document summary' })
    expect(within(strip).getByText('Verified', { selector: 'dt' }).nextElementSibling).toHaveTextContent('1')
    expect(within(strip).getByText('Partial', { selector: '.chip' })).toBeInTheDocument()
  })
})

describe('DetailsPage while the agent is still working', () => {
  const working = (processing: DocumentResult['processing'], over: Partial<DocumentResult> = {}): DocumentResult => ({
    id: 'p1', filename: 'busy.png', fields: [], rule_results: [], processing, ...over,
  })
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
  afterEach(() => vi.useRealTimers())

  it('follows a queued or running document every second and shows the data when it is done', async () => {
    vi.mocked(api.getDocument)
      .mockResolvedValueOnce(working('queued'))
      .mockResolvedValueOnce(working('running', { events: [{ at: 't', kind: 'recovery', field: 'total', message: 'Total unclear -> enhanced image -> re-read -> verified' }] }))
      .mockResolvedValue({ ...doc, id: 'p1', processing: 'done' })
    render(<DetailsPage docId="p1" />)
    expect(await screen.findByRole('heading', { name: 'busy.png' })).toBeInTheDocument()
    expect(screen.getByText('Waiting for the agent to start')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Document summary' })).not.toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(1000))
    expect(await screen.findByText('Total unclear → enhanced image → re-read → verified')).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(1000))
    expect(await screen.findByRole('region', { name: 'Document summary' })).toBeInTheDocument()
    const calls = vi.mocked(api.getDocument).mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(api.getDocument).toHaveBeenCalledTimes(calls)
  })

  it('does not poll a finished document', async () => {
    vi.mocked(api.getDocument).mockResolvedValue({ ...doc, processing: 'done' })
    render(<DetailsPage docId="d1" />)
    await screen.findByRole('heading', { name: 'invoice.png' })
    await act(() => vi.advanceTimersByTimeAsync(5000))
    expect(api.getDocument).toHaveBeenCalledTimes(1)
  })

  it('stops at a failed job and shows a fixed error', async () => {
    vi.mocked(api.getDocument)
      .mockResolvedValueOnce(working('running'))
      .mockResolvedValue(working('failed', { warnings: ['Processing failed at /srv/uploads/x'] }))
    render(<DetailsPage docId="p1" />)
    await screen.findByRole('heading', { name: 'busy.png' })
    await act(() => vi.advanceTimersByTimeAsync(1100))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('The document could not be processed')
    expect(alert).not.toHaveTextContent('/srv')
    expect(screen.queryByText(/Processing failed at/)).not.toBeInTheDocument()
    const calls = vi.mocked(api.getDocument).mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(api.getDocument).toHaveBeenCalledTimes(calls)
  })

  it('stops polling when the page is left', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(working('running'))
    const { unmount } = render(<DetailsPage docId="p1" />)
    await screen.findByRole('heading', { name: 'busy.png' })
    await act(() => vi.advanceTimersByTimeAsync(2500))
    unmount()
    const calls = vi.mocked(api.getDocument).mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(api.getDocument).toHaveBeenCalledTimes(calls)
  })
})

describe('DetailsPage is read-only and shows completed data', () => {
  const completed: DocumentResult = {
    id: 'c1',
    filename: 'healed.png',
    processing: 'done',
    outcome: 'partial',
    rule_results: [],
    events: [],
    recovery_events: [
      { id: 'r0-total-1', run: 0, at: '2026-12-15T14:28:10Z', field: 'total', attempt: 1, original_value: 'Rs. 2,5O0', detected_error: 'Amounts do not add up',
        error_category: 'arithmetic_mismatch', diagnosis: 'The total may be misread.', method: 'enhance_reocr', recovered_value: null,
        confidence_before: null, confidence_after: null, validation_result: 'not_checked', outcome: 'unsuccessful' },
      { id: 'r0-total-2', run: 0, at: '2026-12-15T14:28:11Z', field: 'total', attempt: 2, original_value: 'Rs. 2,5O0', detected_error: 'Amounts do not add up',
        error_category: 'arithmetic_mismatch', diagnosis: 'The total may be misread.', method: 'alt_ocr', recovered_value: '25,000.00',
        confidence_before: null, confidence_after: 0.9, validation_result: 'passed', outcome: 'recovered' },
    ],
    fields: [
      { field: 'invoice_number', original_value: 'INV-1', final_value: 'INV-1', status: 'verified', source: { page: 1, bbox: [1, 2, 30, 40] } },
      { field: 'total', original_value: 'Rs. 2,5O0', final_value: '25,000.00', status: 'healed', method: 'alt_ocr', source: { page: 1, bbox: [1, 2, 30, 40] },
        evidence: { kind: 'document', page: 1, bbox: [1, 2, 30, 40] }, recovery_history: [{ attempt: 1, method: 'enhance_reocr', result: null, confidence: null }, { attempt: 2, method: 'alt_ocr', result: '25,000.00', confidence: 0.9 }] },
      { field: 'tax', original_value: null, final_value: '3,814.00', status: 'derived', method: 'derive',
        evidence: { kind: 'formula', formula: 'subtotal * rate / 100', inputs: { subtotal: '21,186.00', tax_rate: '18' } } },
      { field: 'vendor_name', original_value: null, final_value: 'Asha Traders', status: 'from_history', method: 'history',
        evidence: { kind: 'history', source_documents: ['old1'], note: 'Same GSTIN as the earlier invoice' } },
      { field: 'vendor_phone', original_value: null, final_value: null, status: 'not_recoverable', reason: 'No phone number was found anywhere' },
    ],
  }
  beforeEach(() => vi.mocked(api.getDocument).mockResolvedValue(completed))

  it('has no text box, and no button or link to review, accept, correct, reject or enter a value', async () => {
    render(<DetailsPage docId="c1" />)
    await screen.findByRole('heading', { name: 'healed.png' })
    expect(screen.queryAllByRole('textbox')).toHaveLength(0)
    expect(screen.queryAllByRole('button', { name: /review|accept|correct|reject|confirm|enter|edit/i })).toHaveLength(0)
    expect(screen.queryAllByRole('link', { name: /review/i })).toHaveLength(0)
    await userEvent.click(screen.getAllByRole('button', { name: /why/i })[0])
    expect(screen.queryAllByRole('textbox')).toHaveLength(0)
  })

  it('puts the original page on the left and the completed data on the right', async () => {
    render(<DetailsPage docId="c1" />)
    const page = await screen.findByRole('region', { name: 'Page image' })
    const data = screen.getByRole('heading', { name: 'Completed data' })
    expect(page.compareDocumentPosition(data) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByAltText('Document page')).toBeInTheDocument()
  })

  it('opens the before and after, and every attempt, when a healed value is clicked', async () => {
    render(<DetailsPage docId="c1" />)
    await screen.findByRole('heading', { name: 'healed.png' })
    await userEvent.click(screen.getByRole('button', { name: 'Total' }))
    const evidence = screen.getByRole('heading', { name: 'Evidence for Total' }).closest('section')!
    const ba = within(evidence).getByRole('group', { name: 'Before and after' })
    expect(within(ba).getByText('Rs. 2,5O0')).toBeInTheDocument()
    expect(within(ba).getByText('25,000.00')).toBeInTheDocument()
    expect(within(evidence).getAllByRole('listitem', { name: /Attempt/ })).toHaveLength(2)
    expect(within(evidence).getByText('Nothing readable came out of this attempt.')).toBeInTheDocument()
  })

  it('opens the formula and its inputs for a derived value', async () => {
    render(<DetailsPage docId="c1" />)
    await screen.findByRole('heading', { name: 'healed.png' })
    await userEvent.click(screen.getByRole('button', { name: 'GST' }))
    const evidence = screen.getByRole('heading', { name: 'Evidence for GST' }).closest('section')!
    expect(within(evidence).getByText('Calculated as subtotal * rate / 100')).toBeInTheDocument()
    expect(within(within(evidence).getByRole('list', { name: 'Inputs' })).getByText('21,186.00')).toBeInTheDocument()
  })

  it('opens the source document link for a value filled from history', async () => {
    render(<DetailsPage docId="c1" />)
    await screen.findByRole('heading', { name: 'healed.png' })
    await userEvent.click(screen.getByRole('button', { name: 'Vendor' }))
    const evidence = screen.getByRole('heading', { name: 'Evidence for Vendor' }).closest('section')!
    expect(within(evidence).getByRole('link', { name: 'Source document' })).toHaveAttribute('href', '#/doc/old1')
    expect(within(evidence).getByText('Same GSTIN as the earlier invoice')).toBeInTheDocument()
  })

  it('shows why a field could not be recovered', async () => {
    render(<DetailsPage docId="c1" />)
    await screen.findByRole('heading', { name: 'healed.png' })
    await userEvent.click(screen.getByRole('button', { name: 'Vendor phone' }))
    const evidence = screen.getByRole('heading', { name: 'Evidence for Vendor phone' }).closest('section')!
    expect(within(evidence).getByText('No phone number was found anywhere')).toBeInTheDocument()
  })
})
