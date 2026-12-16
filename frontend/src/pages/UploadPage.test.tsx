import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { saveSettings } from '../settings'
import { MAX_BYTES, checkFile } from '../lib/upload'
import type { DocumentResult } from '../types'
import { UploadPage } from './UploadPage'

const job = (id: string, processing: DocumentResult['processing'], over: Partial<DocumentResult> = {}): DocumentResult => ({
  id, filename: 'a.png', fields: [], rule_results: [], processing, ...over,
})
const STARTED = { id: 'abc', processing: 'queued' as const }

vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), uploadDocument: vi.fn(), listSamples: vi.fn(), runSample: vi.fn(), getDocument: vi.fn() }))

const SAMPLES = [
  { name: 'clean', title: 'Clean invoice', description: 'Everything verifies.' },
  { name: 'blurred_total', title: 'Blurred total', description: 'The total cannot be read.' },
]

function choose(file: File) {
  fireEvent.change(screen.getByLabelText(/choose a document/i), { target: { files: [file] } })
}

describe('UploadPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    localStorage.clear()
    vi.mocked(api.listSamples).mockResolvedValue(SAMPLES)
  })

  it('rejects unsupported files without calling the server', () => {
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'notes.txt', { type: 'text/plain' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use PDF, JPG, JPEG or PNG')
    expect(api.uploadDocument).not.toHaveBeenCalled()
  })

  it('rejects a file over 15 MB on the client with a clear message', () => {
    const big = new File(['x'], 'scan.pdf', { type: 'application/pdf' })
    Object.defineProperty(big, 'size', { value: MAX_BYTES + 1 })
    expect(checkFile(big)).toMatch(/larger than 15 MB/)
    render(<UploadPage onUploaded={() => {}} />)
    choose(big)
    expect(screen.getByRole('alert')).toHaveTextContent('File is larger than 15 MB')
    expect(api.uploadDocument).not.toHaveBeenCalled()
  })

  it('applies the same checks to a dropped file', async () => {
    vi.mocked(api.uploadDocument).mockResolvedValue({ id: 'dropped', processing: 'queued' })
    vi.mocked(api.getDocument).mockResolvedValue(job('dropped', 'done'))
    const onUploaded = vi.fn()
    render(<UploadPage onUploaded={onUploaded} />)
    const zone = screen.getByText(/drop an invoice here/i).closest('label')!
    fireEvent.drop(zone, { dataTransfer: { files: [new File(['x'], 'bad.exe')] } })
    expect(screen.getByRole('alert')).toHaveTextContent('Unsupported file type')
    fireEvent.drop(zone, { dataTransfer: { files: [new File(['x'], 'good.png')] } })
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('dropped'))
  })

  it('uploads a supported file, shows progress and reports the new document id when the job is done', async () => {
    let finish: (value: never) => void = () => {}
    vi.mocked(api.uploadDocument).mockReturnValue(new Promise((resolve) => (finish = resolve as typeof finish)))
    vi.mocked(api.getDocument).mockResolvedValue(job('abc', 'done'))
    const onUploaded = vi.fn()
    render(<UploadPage onUploaded={onUploaded} />)
    choose(new File(['x'], 'a.png', { type: 'image/png' }))
    expect(await screen.findByText('Reading the invoice, checking totals...')).toBeInTheDocument()
    finish(STARTED as never)
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('abc'))
  })

  it('does not run a second job while one is being followed', async () => {
    vi.mocked(api.uploadDocument).mockResolvedValue(STARTED)
    vi.mocked(api.getDocument).mockResolvedValue(job('abc', 'running'))
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'a.png', { type: 'image/png' }))
    await screen.findByText('The agent is reading and checking the invoice')
    expect(screen.getByLabelText(/choose a document/i)).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Run sample: Blurred total' })).toBeDisabled()
  })

  describe('following the job', () => {
    beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
    afterEach(() => vi.useRealTimers())

    it('shows the live steps while the agent works, polls every second, then opens the document', async () => {
      vi.mocked(api.uploadDocument).mockResolvedValue(STARTED)
      vi.mocked(api.getDocument)
        .mockResolvedValueOnce(job('abc', 'queued'))
        .mockResolvedValueOnce(job('abc', 'running', { events: [{ at: 't', kind: 'recovery', field: 'total', message: 'Total unclear -> enhanced image -> re-read -> verified' }] }))
        .mockResolvedValue(job('abc', 'done'))
      const onUploaded = vi.fn()
      render(<UploadPage onUploaded={onUploaded} />)
      choose(new File(['x'], 'a.png', { type: 'image/png' }))
      expect(await screen.findByText('Waiting for the agent to start')).toBeInTheDocument()
      await act(() => vi.advanceTimersByTimeAsync(1000))
      expect(await screen.findByText('Total unclear → enhanced image → re-read → verified')).toBeInTheDocument()
      expect(onUploaded).not.toHaveBeenCalled()
      await act(() => vi.advanceTimersByTimeAsync(1000))
      await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('abc'))
      expect(onUploaded).toHaveBeenCalledTimes(1)
      const calls = vi.mocked(api.getDocument).mock.calls.length
      await act(() => vi.advanceTimersByTimeAsync(10_000))
      expect(api.getDocument).toHaveBeenCalledTimes(calls)
    })

    it('stops at a failed job, shows a fixed error and does not open the document', async () => {
      vi.mocked(api.uploadDocument).mockResolvedValue(STARTED)
      vi.mocked(api.getDocument)
        .mockResolvedValueOnce(job('abc', 'running'))
        .mockResolvedValue(job('abc', 'failed', { warnings: ['failed at /srv/uploads/x'] }))
      const onUploaded = vi.fn()
      render(<UploadPage onUploaded={onUploaded} />)
      choose(new File(['x'], 'a.png', { type: 'image/png' }))
      await waitFor(() => expect(api.getDocument).toHaveBeenCalledTimes(1))
      await act(() => vi.advanceTimersByTimeAsync(1100))
      const alert = await screen.findByRole('alert')
      expect(alert).toHaveTextContent('The document could not be processed. Try uploading it again.')
      expect(alert).not.toHaveTextContent('/srv')
      expect(onUploaded).not.toHaveBeenCalled()
      const calls = vi.mocked(api.getDocument).mock.calls.length
      await act(() => vi.advanceTimersByTimeAsync(10_000))
      expect(api.getDocument).toHaveBeenCalledTimes(calls)
      expect(screen.getByLabelText(/choose a document/i)).toBeEnabled()
    })

    it('stops polling when the page is closed', async () => {
      vi.mocked(api.uploadDocument).mockResolvedValue(STARTED)
      vi.mocked(api.getDocument).mockResolvedValue(job('abc', 'running'))
      const { unmount } = render(<UploadPage onUploaded={() => {}} />)
      choose(new File(['x'], 'a.png', { type: 'image/png' }))
      await waitFor(() => expect(api.getDocument).toHaveBeenCalledTimes(1))
      await act(() => vi.advanceTimersByTimeAsync(2500))
      unmount()
      const calls = vi.mocked(api.getDocument).mock.calls.length
      await act(() => vi.advanceTimersByTimeAsync(10_000))
      expect(api.getDocument).toHaveBeenCalledTimes(calls)
    })
  })

  it.each([
    [429, 'Too many uploads. Wait a few minutes and try again.', /wait a few minutes/i],
    [413, 'File is larger than 15 MB.', /under 15 MB/],
    [415, 'Unsupported file type. Use PDF, JPG, JPEG or PNG.', /Use a PDF/],
    [422, 'Cannot read this document: no page', /readable invoice/],
    [503, 'Text recognition is unavailable on the server: x', /not available right now/],
  ])('shows the server message verbatim and guidance for %i', async (status, message, hint) => {
    vi.mocked(api.uploadDocument).mockRejectedValue(new api.ApiError(message, status))
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'a.pdf', { type: 'application/pdf' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(alert).toHaveTextContent(hint)
  })

  it('lists samples and runs one', async () => {
    vi.mocked(api.runSample).mockResolvedValue({ id: 's1', processing: 'queued' })
    vi.mocked(api.getDocument).mockResolvedValue(job('s1', 'done'))
    const onUploaded = vi.fn()
    render(<UploadPage onUploaded={onUploaded} />)
    expect(await screen.findByText('Blurred total')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Run sample: Blurred total' }))
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('s1'))
    expect(api.runSample).toHaveBeenCalledWith('blurred_total')
  })

  it('says which vision provider is selected and what no key means', async () => {
    render(<UploadPage onUploaded={() => {}} />)
    expect(await screen.findByText(/Vision provider: the server's setting/)).toHaveTextContent(/marked not recoverable/)
    saveSettings({ provider: 'nvidia', apiKey: 'k', model: '' })
    render(<UploadPage onUploaded={() => {}} />)
    expect(await screen.findByText(/Vision provider: NVIDIA, with your key/)).toBeInTheDocument()
  })
})
