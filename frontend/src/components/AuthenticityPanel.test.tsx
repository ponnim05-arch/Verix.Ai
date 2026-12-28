import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { Authenticity, Finding } from '../apitypes'
import { AuthenticityPanel } from './AuthenticityPanel'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), getAuthenticity: vi.fn(),
}))

const finding = (changes: Partial<Finding>): Finding => ({
  check: 'pdf_overlay', strength: 'strong', title: 'A printed value was covered', detail: 'It is still in the file.', field: null,
  page: 1, bbox: [100, 200, 300, 240], before: '11,800.00', after: '91,800.00', ...changes,
})

const report = (changes: Partial<Authenticity> = {}): Authenticity => ({
  version: 1, verdict: 'potentially_forged', headline: 'This invoice shows direct signs of having been changed.',
  reasons: ['A printed value was covered (11,800.00 → 91,800.00).'], risk_points: 85,
  findings: [finding({}), finding({ check: 'words', strength: 'moderate', title: 'The words differ', bbox: null, before: '11800', after: '91800' })],
  checks: [
    { id: 'image_detector', label: 'Pretrained detector (optional)', status: 'not_run', summary: 'Not installed.' },
    { id: 'pdf_overlay', label: 'Covered or replaced text', status: 'flagged', summary: '1 covered value.' },
    { id: 'pdf_history', label: 'Earlier versions', status: 'passed', summary: 'One version.' },
  ],
  file: { sha256: 'ab'.repeat(32), size: 10, type: 'pdf', kind: 'digital_pdf', pages: 1, facts: { 'PDF made by': 'Maker 1' } },
  gstin: { number: '27AAPFU0939F1ZV', valid_format: true, state: 'Maharashtra', registry: 'unavailable', registry_note: 'External verification unavailable: no GSTIN register is connected to this server.' },
  qr: { kind: 'none', signature: 'not_applicable', note: 'No QR code was found.', fields: {} },
  pictures: [{ name: 'earlier', title: 'Page 1 as an earlier version shows it', note: 'From the file itself.' }],
  limits: ['This is evidence for a person to weigh.'], analysed_at: '2026-12-28T06:00:00Z', ...changes,
})

const show = async (r: Authenticity) => {
  vi.mocked(api.getAuthenticity).mockResolvedValue(r)
  render(<AuthenticityPanel docId="d1" />)
  await screen.findByText(r.headline)
}

beforeEach(() => vi.resetAllMocks())

describe('AuthenticityPanel', () => {
  it('shows the verdict, the points as no probability, and the report download', async () => {
    await show(report())
    expect(screen.getByText('Potentially forged')).toBeInTheDocument()
    expect(screen.getByText(/Not a probability/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Download report' })).toHaveAttribute('href', '/api/documents/d1/authenticity/report')
  })

  it('shows what stood there before only when the file itself proves it', async () => {
    await show(report())
    expect(screen.getByText('11,800.00').tagName).toBe('DEL')
    expect(screen.getByText(/expected 11800, page says/)).toBeInTheDocument()
  })

  it('marks the places on the page, numbered like the list, and follows a click from either side', async () => {
    await show(report({ findings: [finding({}), finding({ title: 'Second place', bbox: [10, 20, 30, 40] })] }))
    const image = screen.getByAltText('The invoice page')
    Object.defineProperty(image, 'naturalWidth', { value: 1000 })
    Object.defineProperty(image, 'naturalHeight', { value: 2000 })
    fireEvent.load(image)
    const second = screen.getByRole('button', { name: 'Finding 2: Second place' })
    expect(second).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(screen.getByRole('button', { name: 'Second place' }))
    expect(second).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Finding 1: A printed value was covered' }))
    expect(screen.getByRole('button', { name: 'Second place' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('says which checks did not run instead of counting them as passed', async () => {
    await show(report())
    expect(screen.getByText('2 of 3 could be carried out, 1 flagged')).toBeInTheDocument()
    expect(screen.getByText('Not run')).toBeInTheDocument()
    expect(screen.getByText(/External verification unavailable/)).toBeInTheDocument()
  })

  it('explains a document that was never checked, and a failure', async () => {
    vi.mocked(api.getAuthenticity).mockRejectedValueOnce(new api.ApiError('This document has no authenticity check.', 404))
    const first = render(<AuthenticityPanel docId="old" />)
    expect(await screen.findByText('This document has no authenticity check.')).toBeInTheDocument()
    first.unmount()
    vi.mocked(api.getAuthenticity).mockRejectedValueOnce(new api.ApiError('Storage is unavailable.', 503))
    render(<AuthenticityPanel docId="d1" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
  })
})
