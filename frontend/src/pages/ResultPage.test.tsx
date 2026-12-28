import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { Verdict } from '../apitypes'
import { finding, report } from '../test-authenticity'
import type { DocumentResult } from '../types'
import { ResultPage } from './ResultPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), getDocument: vi.fn(), deleteDocument: vi.fn(), getAuthenticity: vi.fn(),
}))

const doc: DocumentResult = {
  id: 'd1', filename: 'invoice.pdf', rule_results: [], processing: 'done',
  fields: [
    { field: 'vendor_name', original_value: 'Acme', final_value: 'Acme', status: 'verified' },
    { field: 'total', original_value: '(;)', final_value: null, status: 'not_recoverable' },
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
  window.location.hash = '#/doc/d1'
  vi.mocked(api.getDocument).mockResolvedValue(doc)
})

describe('ResultPage', () => {
  it.each<[Verdict, string, RegExp]>([
    ['likely_genuine', 'Likely genuine', /does not prove who sent/],
    ['suspicious', 'Suspicious', /does not prove the invoice is fake/],
    ['potentially_forged', 'Potentially forged', /not legal proof/],
    ['unverified', 'Unverified – Requires review', /does not mean the invoice is fake, and it does not mean it is genuine/],
  ])('gives one outcome for %s and says what it does not prove', async (verdict, label, caution) => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({}, { verdict }))
    render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('heading', { level: 1, name: label })).toBeInTheDocument()
    expect(screen.getByText(caution)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'What to do next' })).toBeInTheDocument()
  })

  it('keeps technical details off the page but one link away', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({}, { risk_points: 85 }))
    render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('link', { name: 'See full details' })).toHaveAttribute('href', '#/doc/d1/details')
    expect(document.body).not.toHaveTextContent(/risk points|SHA-256|OCR|confidence|auto-healed/i)
  })

  it('opens the evidence with the button', async () => {
    vi.mocked(api.getAuthenticity).mockResolvedValue(report({ pdf_overlay: 'flagged' }, { verdict: 'potentially_forged', findings: [finding()] }))
    render(<ResultPage docId="d1" />)
    const button = await screen.findByRole('button', { name: 'View Evidence' })
    expect(screen.getByText('It is still in the file.')).not.toBeVisible()
    await userEvent.click(button)
    expect(screen.getByText('It is still in the file.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Hide Evidence' })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('link', { name: 'Download Report' })).toHaveAttribute('href', '/api/documents/d1/authenticity/report')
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
    expect(document.body).not.toHaveTextContent(/genuine|forged/i)
    expect(screen.getByRole('link', { name: 'See full details' })).toBeInTheDocument()
  })

  it('shows the progress of a running job and offers a way on after a failed one', async () => {
    vi.mocked(api.getDocument).mockResolvedValueOnce({ ...doc, processing: 'running' })
    const first = render(<ResultPage docId="d1" />)
    expect(await screen.findByRole('heading', { name: 'Checking your invoice' })).toBeInTheDocument()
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
