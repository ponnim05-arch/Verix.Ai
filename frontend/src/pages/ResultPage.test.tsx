import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { ReviewView, Verdict } from '../apitypes'
import { finding, report } from '../test-authenticity'
import type { DocumentResult } from '../types'
import { ResultPage } from './ResultPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), getDocument: vi.fn(), deleteDocument: vi.fn(), getAuthenticity: vi.fn(), getReview: vi.fn(), decideReview: vi.fn(),
}))

const doc: DocumentResult = {
  id: 'd1', filename: 'invoice.pdf', rule_results: [], processing: 'done',
  fields: [
    { field: 'vendor_name', original_value: 'Acme', final_value: 'Acme', status: 'verified' },
    { field: 'total', original_value: '(;)', final_value: null, status: 'not_recoverable' },
  ],
}

const REVIEW: ReviewView = { status: 'none', entries: [], may_decide: true, labels: {} }

beforeEach(() => {
  vi.resetAllMocks()
  window.location.hash = '#/doc/d1'
  vi.mocked(api.getDocument).mockResolvedValue(doc)
  vi.mocked(api.getReview).mockResolvedValue(REVIEW)
})

describe('ResultPage', () => {
  it.each<[Verdict, string, RegExp]>([
    ['likely_genuine', 'Likely Genuine', /does not prove who sent/],
    ['suspicious', 'Suspicious / Requires Investigation', /does not prove the invoice is fake/],
    ['potentially_forged', 'Edited / Manipulation Detected', /not legal proof/],
    ['ai_generated', 'Potentially AI-Generated or Reconstructed', /Do not treat it as the original/],
    ['unverified', 'Unverified / Insufficient Evidence', /does not mean the invoice is fake, and it does not mean it is genuine/],
  ])('gives one outcome for %s and says what it does not prove', async (verdict, label, caution) => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({}, { verdict }))
    render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('heading', { level: 1, name: label })).toBeInTheDocument()
    expect(screen.getByText(caution)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'What should you do next?' })).toBeInTheDocument()
  })

  it('groups the checks by their own result and never counts one that did not run as passed', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({ pdf_overlay: 'flagged', gst_register: 'unavailable', qr: 'not_applicable', provenance: 'inconclusive' }, { verdict: 'potentially_forged', findings: [finding()] }))
    render(<ResultPage docId="d1" />)
    const card = (await screen.findByRole('heading', { name: 'Key findings' })).closest('section')!
    const group = (name: string) => within(card).getByText(name, { selector: '.key-title' }).closest('details')!
    expect(within(group('Failed')).getByText('A printed value was covered')).toBeInTheDocument()
    expect(within(group('Not available')).getAllByRole('listitem', { hidden: true })).toHaveLength(2)
    expect(within(group('Inconclusive')).getByText('provenance')).toBeInTheDocument()
    expect(within(group('Passed')).queryByText('gst_register')).not.toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/risk points|% sure|probability/i)
  })

  it('shows for a finding what was checked, the evidence, the reliability and the limits', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({ pdf_overlay: 'flagged' }, {
      verdict: 'potentially_forged', findings: [finding()], timeline: [{ at: null, what: 'It was saved again.', source: 'File structure' }],
    }))
    render(<ResultPage docId="d1" />)
    const section = (await screen.findByText('PDF structure', { selector: '.section-title' })).closest('details')!
    for (const text of ['pdf_overlay looks at', 'pdf_overlay cannot', 'Strong evidence', 'It is still in the file.', 'It was saved again.']) expect(within(section).getByText(text)).toBeInTheDocument()
    expect(within(section).getByText('11,800.00').tagName).toBe('DEL')
    expect(within(section).getByText(/rarely wrong/)).toBeInTheDocument()
    expect(document.querySelectorAll('.section')).toHaveLength(10)
    expect(screen.getByRole('link', { name: 'Download Report' })).toHaveAttribute('href', '/api/documents/d1/authenticity/report')
    expect(screen.getByRole('link', { name: 'Download evidence files' })).toHaveAttribute('href', '/api/documents/d1/authenticity/evidence-pack')
  })

  it('marks the places on the page, follows a click from either side, and enlarges the page', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({ pdf_overlay: 'flagged' }, { findings: [finding(), finding({ title: 'Second place', bbox: [10, 20, 30, 40] })] }))
    render(<ResultPage docId="d1" />)
    const image = await screen.findByAltText('The invoice page')
    Object.defineProperty(image, 'naturalWidth', { value: 1000 })
    Object.defineProperty(image, 'naturalHeight', { value: 2000 })
    fireEvent.load(image)
    const second = screen.getByRole('button', { name: 'Finding 2: Second place' })
    expect(second).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(within(document.querySelector<HTMLElement>('.mark-list')!).getByRole('button', { name: /Second place/ }))
    expect(second).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Zoom in' }))
    expect(screen.getByText('150%')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Whole page' }))
    expect(screen.getByRole('button', { name: 'Zoom out' })).toBeDisabled()
  })

  it('keeps a person’s decision apart from the automatic result', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({}, { verdict: 'suspicious' }))
    vi.mocked(api.decideReview).mockResolvedValue({ status: 'accepted', entries: [{ at: '2026-12-28T06:00:00Z', by: 'Me', decision: 'accepted', label: 'Accepted as genuine', note: 'Called them', automatic: 'Suspicious' }] })
    render(<ResultPage docId="d1" />)
    await userEvent.click(await screen.findByRole('button', { name: 'Save decision' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose one')
    await userEvent.click(screen.getByLabelText('Accept the invoice'))
    await userEvent.type(screen.getByLabelText('Note (optional)'), 'Called them')
    await userEvent.click(screen.getByRole('button', { name: 'Save decision' }))
    expect(await screen.findByText('Accepted as genuine')).toBeInTheDocument()
    expect(api.decideReview).toHaveBeenCalledWith('d1', 'accepted', 'Called them')
    expect(screen.getByRole('heading', { level: 1, name: 'Suspicious / Requires Investigation' })).toBeInTheDocument()
  })

  it('offers no decision to somebody who may not decide', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report())
    vi.mocked(api.getReview).mockResolvedValue({ ...REVIEW, may_decide: false })
    render(<ResultPage docId="d1" />)
    expect(await screen.findByText(/Somebody else in your organization decides/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save decision' })).not.toBeInTheDocument()
  })

  it('says that a value could not be read instead of showing the bad reading', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report())
    render(<ResultPage docId="d1" />)
    const details = (await screen.findByRole('heading', { name: 'Invoice details' })).closest('section')!
    expect(within(details).getByText('Acme')).toBeInTheDocument()
    expect(within(details).getAllByText('Could not be read').length).toBeGreaterThan(0)
    expect(details).not.toHaveTextContent('(;)')
  })

  it('never shows an outcome when there is none, and keeps the way to the details', async () => {
    vi.mocked(api.getAuthenticity).mockRejectedValue(new api.ApiError('This document has no authenticity check.', 404))
    render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('heading', { name: 'No result for this invoice' })).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/genuine|manipulation detected/i)
    expect(screen.getByRole('link', { name: 'See how each value was read' })).toBeInTheDocument()
  })

  it('shows the progress of a running job and offers a way on after a failed one', async () => {
    const events = [{ at: 't', kind: 'recovery' as const, field: 'total', message: 'Total unclear -> enhanced image -> re-read' }, { at: 't', kind: 'rule' as const, field: null, message: 'Examining the PDF and image structure' }]
    vi.mocked(api.getDocument).mockResolvedValueOnce({ ...doc, processing: 'running', events })
    const first = render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('heading', { name: 'Checking your invoice' })).toBeInTheDocument()
    expect(screen.getByText('Step 2 of 6: Examining the PDF and image structure')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/enhanced image/)
    first.unmount()
    vi.mocked(api.getDocument).mockResolvedValue({ ...doc, processing: 'failed' })
    render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('link', { name: 'Try another file' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('could not be processed')
  })

  it('asks before deleting, then goes to the history', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report())
    vi.mocked(api.deleteDocument).mockResolvedValue(undefined)
    render(<ResultPage docId="d1" />)
    await userEvent.click(await screen.findByRole('button', { name: 'Delete result' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.deleteDocument).toHaveBeenCalledWith('d1'))
    await waitFor(() => expect(window.location.hash).toBe('#/history'))
  })
})
