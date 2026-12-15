import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { ToastProvider } from '../toast'
import type { DocumentResult, FieldRecord } from '../types'
import { ResultsPage } from './ResultsPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getDocument: vi.fn(), reviewField: vi.fn(), removeReview: vi.fn(), deleteDocument: vi.fn(), recoverDocument: vi.fn(),
}))

const blurred: FieldRecord = { field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'needs_review', state: 'needs_review', source: { page: 1, bbox: [1, 2, 3, 4] } }
const tax: FieldRecord = { field: 'tax', original_value: '38', final_value: null, status: 'needs_review', state: 'needs_review', source: { page: 1, bbox: [5, 6, 7, 8] } }
const base: DocumentResult = {
  id: 'd1', filename: 'blurred.png', rule_results: [], recovery_runs: 0,
  fields: [{ field: 'invoice_number', original_value: 'INV-1', final_value: 'INV-1', status: 'verified', state: 'verified' }, blurred, tax],
}
const recovered: FieldRecord = { ...blurred, final_value: '2,500.00', status: 'recovered_verified', state: 'recovered' }
const after: DocumentResult = { ...base, recovery_runs: 1, fields: [base.fields[0], recovered, tax] }

const show = () => render(<ToastProvider><ResultsPage docId="d1" /></ToastProvider>)
const retry = () => screen.findByRole('button', { name: /retry with intelligent recovery/i })

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getDocument).mockResolvedValue(base)
})
afterEach(() => vi.useRealTimers())

describe('Retry with Intelligent Recovery', () => {
  it('offers the retry and says how many runs were used, without inventing a limit', async () => {
    show()
    expect(await retry()).toBeEnabled()
    expect(screen.getByText('Recovery runs used: 0')).toBeInTheDocument()
    expect(screen.queryByText(/of up to/i)).not.toBeInTheDocument()
  })

  it('is absent when no field needs review', async () => {
    vi.mocked(api.getDocument).mockResolvedValue({ ...base, fields: [base.fields[0]] })
    show()
    await screen.findByRole('heading', { name: 'blurred.png' })
    expect(screen.queryByRole('button', { name: /retry with intelligent recovery/i })).not.toBeInTheDocument()
  })

  it('is disabled, with the reason, when every open field is reviewed or has no source region', async () => {
    const reviewed: FieldRecord = { ...blurred, review: { at: '2026-12-15T10:00:00Z', decision: 'corrected', value: '1' } }
    vi.mocked(api.getDocument).mockResolvedValue({ ...base, fields: [reviewed, { ...tax, source: null }] })
    show()
    expect(await retry()).toBeDisabled()
    expect(screen.getByText(/nothing to retry/i)).toBeInTheDocument()
  })

  it('shows a running state with an indeterminate indicator and elapsed seconds, and ignores a second click', async () => {
    let finish: (r: { result: DocumentResult; recovered: string[]; still_needs_review: string[] }) => void = () => {}
    vi.mocked(api.recoverDocument).mockReturnValue(new Promise((resolve) => (finish = resolve)))
    show()
    const button = await retry()
    vi.useFakeTimers({ shouldAdvanceTime: true })
    fireEvent.click(button)
    fireEvent.click(button)
    expect(api.recoverDocument).toHaveBeenCalledTimes(1)
    expect(api.recoverDocument).toHaveBeenCalledWith('d1', undefined, expect.objectContaining({ provider: expect.any(String) }))
    const busy = screen.getByRole('button', { name: /recovering/i })
    expect(busy).toBeDisabled()
    expect(busy).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument() // nothing here is a determinate percentage
    expect(screen.getByText(/0 s elapsed/)).toBeInTheDocument()
    await act(async () => { vi.advanceTimersByTime(3000) })
    expect(screen.getByText(/3 s elapsed/)).toBeInTheDocument()
    await act(async () => { finish({ result: after, recovered: ['total'], still_needs_review: ['tax'] }) })
    expect(api.recoverDocument).toHaveBeenCalledTimes(1)
  })

  it('shows the recovered value from the server result and reports a partial outcome', async () => {
    vi.mocked(api.recoverDocument).mockResolvedValue({ result: after, recovered: ['total'], still_needs_review: ['tax'] })
    show()
    await userEvent.click(await retry())
    expect((await screen.findAllByText('Recovered Total; 1 still needs review.')).length).toBeGreaterThan(0)
    const row = document.querySelector('[data-field="total"]') as HTMLElement
    expect(within(row).getByText('2,500.00')).toBeInTheDocument()
    expect(within(row).getByText('Recovered — verified by rule', { selector: '.chip' })).toBeInTheDocument()
    expect(screen.getByText('Recovery runs used: 1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /retry with intelligent recovery/i })).toBeEnabled()
  })

  it('says nothing was recovered and keeps the original values', async () => {
    vi.mocked(api.recoverDocument).mockResolvedValue({ result: { ...base, recovery_runs: 1 }, recovered: [], still_needs_review: ['total', 'tax'] })
    show()
    await userEvent.click(await retry())
    expect((await screen.findAllByText(/Nothing could be recovered — the original values are kept and sent to human review/)).length).toBeGreaterThan(0)
    const row = document.querySelector('[data-field="total"]') as HTMLElement
    expect(within(row).getByText('Needs Human Review', { selector: '.chip' })).toBeInTheDocument()
    expect(screen.queryByText(/Recovered \d/)).not.toBeInTheDocument()
  })

  it.each([
    [409, 'This document has reached its recovery limit.'],
    [409, 'A recovery is already running for this document.'],
    [409, 'The document changed while recovery was running. Reload it and try again.'],
    [429, 'The server is busy. Try again in a moment.'],
    [503, 'Text recognition is unavailable on the server.'],
    [0, 'Could not reach the server. Check your connection and try again.'],
  ])('shows a %i failure as an error, never as success, and leaves the values alone', async (status, message) => {
    vi.mocked(api.recoverDocument).mockRejectedValue(new api.ApiError(message, status))
    show()
    await userEvent.click(await retry())
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(alert).toHaveTextContent('The original values are unchanged.')
    expect(screen.queryByText(/Recovered \d/)).not.toBeInTheDocument()
    const row = document.querySelector('[data-field="total"]') as HTMLElement
    expect(within(row).getByText('Needs Human Review', { selector: '.chip' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /retry with intelligent recovery/i })).toBeEnabled()
  })

  it('reloads the document after a conflict so the page matches the server', async () => {
    vi.mocked(api.recoverDocument).mockRejectedValue(new api.ApiError('The document changed while recovery was running. Reload it and try again.', 409))
    show()
    await userEvent.click(await retry())
    await screen.findByRole('alert')
    await waitFor(() => expect(api.getDocument).toHaveBeenCalledTimes(2))
  })

  it('retries one field from its Why panel and sends only that field', async () => {
    vi.mocked(api.recoverDocument).mockResolvedValue({ result: after, recovered: ['total'], still_needs_review: ['tax'] })
    show()
    await retry()
    const row = document.querySelector('[data-field="total"]') as HTMLElement
    await userEvent.click(within(row).getByRole('button', { name: 'Why' }))
    await userEvent.click(within(row).getByRole('button', { name: 'Retry recovery for this field' }))
    await waitFor(() => expect(api.recoverDocument).toHaveBeenCalledWith('d1', ['total'], expect.anything()))
  })

  it('offers no per-field retry on a field no confirming rule covers', async () => {
    const invoice: FieldRecord = { field: 'invoice_number', original_value: 'I', final_value: null, status: 'needs_review', state: 'needs_review', source: { page: 1, bbox: [1, 1, 2, 2] } }
    const customer: FieldRecord = { ...invoice, field: 'customer_name', original_value: 'A' }
    vi.mocked(api.getDocument).mockResolvedValue({ ...base, fields: [invoice, customer, blurred, tax] })
    show()
    await retry()
    for (const name of ['invoice_number', 'customer_name']) {
      const row = document.querySelector(`[data-field="${name}"]`) as HTMLElement
      await userEvent.click(within(row).getByRole('button', { name: 'Why' }))
      expect(within(row).queryByRole('button', { name: 'Retry recovery for this field' })).not.toBeInTheDocument()
    }
    expect(screen.getByText(/Re-reads 2 fields/)).toBeInTheDocument()
  })

  it('offers no per-field retry on a verified field or one you reviewed', async () => {
    vi.mocked(api.getDocument).mockResolvedValue({ ...base, fields: [base.fields[0], { ...blurred, review: { at: '2026-12-15T10:00:00Z', decision: 'confirmed', value: 'x' } }, tax] })
    show()
    await retry()
    for (const name of ['invoice_number', 'total']) {
      const row = document.querySelector(`[data-field="${name}"]`) as HTMLElement
      await userEvent.click(within(row).getByRole('button', { name: 'Why' }))
      expect(within(row).queryByRole('button', { name: 'Retry recovery for this field' })).not.toBeInTheDocument()
    }
  })
})
