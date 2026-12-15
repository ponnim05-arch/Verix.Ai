import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentSummary } from '../apitypes'
import { summaryCounts } from '../lib/fields'
import { WorkspaceProvider } from '../workspace'
import { filterDocuments } from '../lib/library'
import { LibraryPage } from './LibraryPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), getDocument: vi.fn(), deleteDocument: vi.fn(),
}))

const mk = (id: string, filename: string, created_at: string, needs_review: number, verified = 5): DocumentSummary =>
  ({ id, filename, created_at, verified, recovered: 0, needs_review })
const LIST = [
  mk('a', 'acme-invoice.png', '2026-12-10T10:00:00Z', 0),
  mk('b', 'blurred-total.png', '2026-12-12T10:00:00Z', 2),
  mk('c', 'Zeta.pdf', '2026-12-11T10:00:00Z', 0),
]

describe('filterDocuments', () => {
  const countsOf = (s: DocumentSummary) => summaryCounts(s)
  it('searches by filename without regard to case', () => {
    expect(filterDocuments(LIST, countsOf, 'ZETA', 'all', true).map((s) => s.id)).toEqual(['c'])
  })
  it('filters to documents with fields to review', () => {
    expect(filterDocuments(LIST, countsOf, '', 'review', true).map((s) => s.id)).toEqual(['b'])
  })
  it('filters to fully verified documents', () => {
    expect(filterDocuments(LIST, countsOf, '', 'verified', true).map((s) => s.id)).toEqual(['c', 'a'])
  })
  it('sorts by date either way', () => {
    expect(filterDocuments(LIST, countsOf, '', 'all', true).map((s) => s.id)).toEqual(['b', 'c', 'a'])
    expect(filterDocuments(LIST, countsOf, '', 'all', false).map((s) => s.id)).toEqual(['a', 'c', 'b'])
  })
  it('treats a document whose open fields are all reviewed as not waiting', () => {
    const reviewed = (s: DocumentSummary) => ({ ...summaryCounts(s), needsReview: 0, reviewed: 2 })
    expect(filterDocuments(LIST, reviewed, '', 'review', true)).toEqual([])
  })
})

describe('LibraryPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(api.listDocuments).mockResolvedValue(LIST)
    vi.mocked(api.getStats).mockResolvedValue({ documents: 3, verified: 15, recovered: 0, needs_review: 2 })
    vi.mocked(api.getDocument).mockResolvedValue({ id: 'b', filename: 'blurred-total.png', fields: [], rule_results: [] })
  })

  const show = () => render(<WorkspaceProvider><LibraryPage /></WorkspaceProvider>)
  const names = () => screen.getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('link')[0].textContent)

  it('lists every document newest first and narrows by search and chip', async () => {
    show()
    expect(await screen.findByRole('link', { name: 'Zeta.pdf' })).toBeInTheDocument()
    expect(names()).toEqual(['blurred-total.png', 'Zeta.pdf', 'acme-invoice.png'])
    await userEvent.type(screen.getByLabelText('Search by filename'), 'acme')
    expect(names()).toEqual(['acme-invoice.png'])
    await userEvent.clear(screen.getByLabelText('Search by filename'))
    await userEvent.click(screen.getByRole('button', { name: 'Fully verified' }))
    expect(names()).toEqual(['Zeta.pdf', 'acme-invoice.png'])
    expect(screen.getByRole('button', { name: 'Fully verified' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('says so when nothing matches', async () => {
    show()
    await userEvent.type(await screen.findByLabelText('Search by filename'), 'nothing')
    expect(screen.getByText(/No documents match/)).toBeInTheDocument()
  })

  it('offers export of the whole library', async () => {
    show()
    expect(await screen.findByRole('link', { name: 'Export all JSON' })).toHaveAttribute('href', '/api/export?format=json')
  })

  it('invites an empty library to upload', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, recovered: 0, needs_review: 0 })
    show()
    expect(await screen.findByText('Your library is empty')).toBeInTheDocument()
  })

  it('deletes a document only after confirming', async () => {
    vi.mocked(api.deleteDocument).mockResolvedValue(undefined)
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Zeta.pdf' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(api.deleteDocument).toHaveBeenCalledWith('c')
  })
})
