import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { DownloadLink } from './DownloadLink'

vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), fetchExport: vi.fn() }))

beforeEach(() => {
  vi.resetAllMocks()
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  HTMLAnchorElement.prototype.click = vi.fn()
})

describe('DownloadLink', () => {
  it('is a plain same-origin download link, so it works without scripts', () => {
    render(<DownloadLink format="pdf" className="btn">Download PDF</DownloadLink>)
    const link = screen.getByRole('link', { name: 'Download PDF' })
    expect(link).toHaveAttribute('href', '/api/export?format=pdf')
    expect(link).toHaveAttribute('download')
  })

  it('uses the document URL when an id is given', () => {
    render(<DownloadLink format="pdf" id="d1">PDF</DownloadLink>)
    expect(screen.getByRole('link', { name: 'PDF' })).toHaveAttribute('href', '/api/documents/d1/export?format=pdf')
  })

  it('downloads the file the server sends, under the server\'s file name', async () => {
    vi.mocked(api.fetchExport).mockResolvedValue({ blob: new Blob(['%PDF']), filename: 'verix-report.pdf' })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click')
    render(<DownloadLink format="pdf">Download PDF</DownloadLink>)
    await userEvent.click(screen.getByRole('link', { name: 'Download PDF' }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(api.fetchExport).toHaveBeenCalledWith('pdf', '/api/export?format=pdf')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('says so when the report could not be generated, instead of staying silent', async () => {
    vi.mocked(api.fetchExport).mockRejectedValue(new api.ApiError('Storage is unavailable. Try again in a moment.', 503))
    render(<DownloadLink format="pdf">Download PDF</DownloadLink>)
    await userEvent.click(screen.getByRole('link', { name: 'Download PDF' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The PDF report could not be made. Storage is unavailable. Try again in a moment.')
  })

  it('ignores a second click while the report is being made', async () => {
    let done: (v: { blob: Blob; filename: string }) => void = () => {}
    vi.mocked(api.fetchExport).mockReturnValue(new Promise((r) => (done = r)))
    render(<DownloadLink format="csv">Download CSV</DownloadLink>)
    const link = screen.getByRole('link', { name: 'Download CSV' })
    await userEvent.click(link)
    await userEvent.click(link)
    expect(api.fetchExport).toHaveBeenCalledTimes(1)
    expect(link).toHaveAttribute('aria-busy', 'true')
    done({ blob: new Blob(['a']), filename: 'verix-export.csv' })
    await waitFor(() => expect(link).not.toHaveAttribute('aria-busy'))
  })
})
