import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { UploadPage } from './UploadPage'

vi.mock('../api')

function choose(file: File) {
  fireEvent.change(screen.getByLabelText(/choose a document/i), { target: { files: [file] } })
}

describe('UploadPage', () => {
  beforeEach(() => vi.resetAllMocks())

  it('rejects unsupported files without calling the server', () => {
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'notes.txt', { type: 'text/plain' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use PDF, JPG, JPEG or PNG')
    expect(api.uploadDocument).not.toHaveBeenCalled()
  })

  it('uploads a supported file and reports the new document id', async () => {
    vi.mocked(api.uploadDocument).mockResolvedValue({ id: 'abc', filename: 'a.png', fields: [], rule_results: [] })
    const onUploaded = vi.fn()
    render(<UploadPage onUploaded={onUploaded} />)
    choose(new File(['x'], 'a.png', { type: 'image/png' }))
    await waitFor(() => expect(onUploaded).toHaveBeenCalledWith('abc'))
  })

  it('shows the server error when the upload fails', async () => {
    vi.mocked(api.uploadDocument).mockRejectedValue(new Error('Cannot read this document'))
    render(<UploadPage onUploaded={() => {}} />)
    choose(new File(['x'], 'a.pdf', { type: 'application/pdf' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot read this document')
  })
})
