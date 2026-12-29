import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { BatchContext } from '../batch-context'
import { MAX_BYTES, checkFile } from '../lib/upload'
import { row } from '../test-authenticity'
import type { DocumentResult } from '../types'
import { UploadPage } from './UploadPage'

const job = (id: string, processing: DocumentResult['processing'], over: Partial<DocumentResult> = {}): DocumentResult => ({
  id, filename: 'a.png', fields: [], rule_results: [], processing, ...over,
})
const STARTED = { id: 'abc', processing: 'queued' as const }

vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), sendDocument: vi.fn(), listSamples: vi.fn(), runSample: vi.fn(), getDocument: vi.fn(), listAuthenticity: vi.fn() }))

const SAMPLES = [
  { name: 'clean', title: 'Clean invoice', description: 'Everything verifies.' },
  { name: 'blurred_total', title: 'Blurred total', description: 'The total cannot be read.' },
]

function choose(...files: File[]) {
  fireEvent.change(screen.getByLabelText(/choose invoice/i), { target: { files } })
}
const start = () => fireEvent.click(screen.getByRole('button', { name: 'Start Analysis' }))

describe('UploadPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    localStorage.clear()
    vi.mocked(api.listSamples).mockResolvedValue(SAMPLES)
    vi.mocked(api.listAuthenticity).mockResolvedValue([])
  })

  it('rejects unsupported files without calling the server', () => {
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'notes.txt', { type: 'text/plain' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use PDF, JPG, JPEG or PNG')
    expect(api.sendDocument).not.toHaveBeenCalled()
  })

  it('rejects a file over 15 MB on the client with a clear message', () => {
    const big = new File(['x'], 'scan.pdf', { type: 'application/pdf' })
    Object.defineProperty(big, 'size', { value: MAX_BYTES + 1 })
    expect(checkFile(big)).toMatch(/larger than 15 MB/)
    render(<UploadPage onUploaded={() => {}} />)
    choose(big)
    expect(screen.getByRole('alert')).toHaveTextContent('File is larger than 15 MB')
    expect(api.sendDocument).not.toHaveBeenCalled()
  })

  it('applies the same checks to a dropped file', async () => {
    vi.mocked(api.sendDocument).mockResolvedValue({ id: 'dropped', processing: 'queued' })
    vi.mocked(api.getDocument).mockResolvedValue(job('dropped', 'done'))
    const onUploaded = vi.fn()
    render(<UploadPage onUploaded={onUploaded} />)
    const zone = screen.getByText(/drop your invoice here/i).closest('label')!
    fireEvent.drop(zone, { dataTransfer: { files: [new File(['x'], 'bad.exe')] } })
    expect(screen.getByRole('alert')).toHaveTextContent('Unsupported file type')
    fireEvent.drop(zone, { dataTransfer: { files: [new File(['x'], 'good.png')] } })
    start()
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('dropped'))
  })

  it('sends nothing before Start Analysis, and lets the file be removed', () => {
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'.repeat(2048)], 'a.png', { type: 'image/png' }))
    expect(screen.getByText('a.png')).toBeInTheDocument()
    expect(screen.getByText('2 KB')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Replace file' })).toBeEnabled()
    expect(api.sendDocument).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Remove a.png' }))
    expect(screen.queryByText('a.png')).not.toBeInTheDocument()
    expect(screen.getByLabelText(/choose invoice/i)).toBeInTheDocument()
  })

  it('shows the share that was really sent, then opens the document when the job is done', async () => {
    let finish: (value: never) => void = () => {}
    let report: (share: number) => void = () => {}
    vi.mocked(api.sendDocument).mockImplementation((_file, onProgress) => {
      report = onProgress
      return new Promise((resolve) => (finish = resolve as typeof finish))
    })
    vi.mocked(api.getDocument).mockResolvedValue(job('abc', 'done'))
    const onUploaded = vi.fn()
    render(<UploadPage onUploaded={onUploaded} />)
    choose(new File(['x'], 'a.png', { type: 'image/png' }))
    start()
    act(() => report(0.4))
    expect(screen.getByRole('progressbar', { name: 'Upload' })).toHaveValue(40)
    expect(screen.getByRole('button', { name: 'Start Analysis' })).toBeDisabled()
    finish(STARTED as never)
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('abc'))
  })

  it('hands several files to the queue, and names the one that cannot be used', () => {
    const add = vi.fn()
    render(<BatchContext.Provider value={{ items: [], busy: false, finished: 0, add }}><UploadPage onUploaded={() => {}} /></BatchContext.Provider>)
    choose(new File(['x'], 'a.png'), new File(['x'], 'b.exe'))
    expect(screen.getByRole('alert')).toHaveTextContent('b.exe: Unsupported file type')
    const files = [new File(['x'], 'a.png'), new File(['x'], 'b.pdf')]
    choose(...files)
    fireEvent.click(screen.getByRole('button', { name: 'Start Analysis of 2 Invoices' }))
    expect(add).toHaveBeenCalledWith(files)
    expect(api.sendDocument).not.toHaveBeenCalled()
  })

  it('gives every invoice of the queue its own result', async () => {
    vi.mocked(api.listAuthenticity).mockResolvedValue([row('d1', 'suspicious')])
    const items = [{ key: 1, name: 'one.pdf', state: 'done' as const, id: 'd1' }, { key: 2, name: 'two.pdf', state: 'waiting' as const }, { key: 3, name: 'sale.pdf', state: 'done' as const, section: 'sale' as const }]
    render(<BatchContext.Provider value={{ items, busy: true, finished: 1, add: vi.fn() }}><UploadPage onUploaded={() => {}} /></BatchContext.Provider>)
    expect(await screen.findByText('Suspicious')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open result' })).toHaveAttribute('href', '#/doc/d1')
    expect(screen.getByText('Waiting')).toBeInTheDocument()
    expect(screen.queryByText('sale.pdf')).not.toBeInTheDocument()
  })

  it('does not run a second job while one is being followed', async () => {
    vi.mocked(api.sendDocument).mockResolvedValue(STARTED)
    vi.mocked(api.getDocument).mockResolvedValue(job('abc', 'running'))
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'a.png', { type: 'image/png' }))
    start()
    await screen.findByRole('heading', { name: 'Checking your invoice' })
    expect(screen.queryByLabelText(/choose invoice/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  describe('following the job', () => {
    beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
    afterEach(() => vi.useRealTimers())

    it('shows the real stages and no technical log while the job runs, polls every second, then opens the document', async () => {
      vi.mocked(api.sendDocument).mockResolvedValue(STARTED)
      vi.mocked(api.getDocument)
        .mockResolvedValueOnce(job('abc', 'queued'))
        .mockResolvedValueOnce(job('abc', 'running', { events: [{ at: 't', kind: 'recovery', field: 'total', message: 'Total unclear -> enhanced image -> re-read -> verified' }, { at: 't', kind: 'rule', field: null, message: 'Examining the PDF and image structure' }] }))
        .mockResolvedValue(job('abc', 'done'))
      const onUploaded = vi.fn()
      render(<UploadPage onUploaded={onUploaded} />)
      choose(new File(['x'], 'a.png', { type: 'image/png' }))
    start()
      expect(await screen.findByText('Step 1 of 6: Reading invoice information')).toBeInTheDocument()
      await act(() => vi.advanceTimersByTimeAsync(1000))
      expect(await screen.findByText('Step 2 of 6: Examining the PDF and image structure')).toBeInTheDocument()
      expect(document.body).not.toHaveTextContent(/enhanced image/)
      expect(onUploaded).not.toHaveBeenCalled()
      await act(() => vi.advanceTimersByTimeAsync(1000))
      await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('abc'))
      expect(onUploaded).toHaveBeenCalledTimes(1)
      const calls = vi.mocked(api.getDocument).mock.calls.length
      await act(() => vi.advanceTimersByTimeAsync(10_000))
      expect(api.getDocument).toHaveBeenCalledTimes(calls)
    })

    it('stops at a failed job, shows a fixed error and does not open the document', async () => {
      vi.mocked(api.sendDocument).mockResolvedValue(STARTED)
      vi.mocked(api.getDocument)
        .mockResolvedValueOnce(job('abc', 'running'))
        .mockResolvedValue(job('abc', 'failed', { warnings: ['failed at /srv/uploads/x'] }))
      const onUploaded = vi.fn()
      render(<UploadPage onUploaded={onUploaded} />)
      choose(new File(['x'], 'a.png', { type: 'image/png' }))
    start()
      await waitFor(() => expect(api.getDocument).toHaveBeenCalledTimes(1))
      await act(() => vi.advanceTimersByTimeAsync(1100))
      const alert = await screen.findByRole('alert')
      expect(alert).toHaveTextContent('The document could not be processed. Try uploading it again.')
      expect(alert).not.toHaveTextContent('/srv')
      expect(onUploaded).not.toHaveBeenCalled()
      const calls = vi.mocked(api.getDocument).mock.calls.length
      await act(() => vi.advanceTimersByTimeAsync(10_000))
      expect(api.getDocument).toHaveBeenCalledTimes(calls)
      expect(screen.getByRole('button', { name: 'Start Analysis' })).toBeEnabled() // the same file can be tried again
    })

    it('stops polling when the page is closed', async () => {
      vi.mocked(api.sendDocument).mockResolvedValue(STARTED)
      vi.mocked(api.getDocument).mockResolvedValue(job('abc', 'running'))
      const { unmount } = render(<UploadPage onUploaded={() => {}} />)
      choose(new File(['x'], 'a.png', { type: 'image/png' }))
    start()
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
    vi.mocked(api.sendDocument).mockRejectedValue(new api.ApiError(message, status))
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'a.pdf', { type: 'application/pdf' }))
    start()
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
    fireEvent.click(screen.getByRole('button', { name: 'Check example: Blurred total' }))
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('s1'))
    expect(api.runSample).toHaveBeenCalledWith('blurred_total')
  })
})
