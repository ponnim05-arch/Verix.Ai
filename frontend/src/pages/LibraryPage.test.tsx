import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentSummary } from '../apitypes'
import { WorkspaceProvider } from '../workspace'
import { filterDocuments } from '../lib/library'
import { LibraryPage } from './LibraryPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), getDocument: vi.fn(), deleteDocument: vi.fn(),
}))

const mk = (id: string, filename: string, created_at: string, not_recoverable: number, verified = 5): DocumentSummary =>
  ({ id, filename, created_at, verified, healed: 0, filled: 0, not_recoverable, processing: 'done' })
const LIST = [
  mk('a', 'acme-invoice.png', '2026-12-10T10:00:00Z', 0),
  mk('b', 'blurred-total.png', '2026-12-12T10:00:00Z', 2),
  mk('c', 'Zeta.pdf', '2026-12-11T10:00:00Z', 0),
]

describe('filterDocuments', () => {
  it('searches by filename without regard to case', () => {
    expect(filterDocuments(LIST, 'ZETA', 'all', true).map((s) => s.id)).toEqual(['c'])
  })
  it('filters to documents with fields that could not be recovered', () => {
    expect(filterDocuments(LIST, '', 'not_recoverable', true).map((s) => s.id)).toEqual(['b'])
  })
  it('filters to documents with auto-healed fields and to documents with filled fields', () => {
    const list = [{ ...LIST[0], healed: 1 }, { ...LIST[1], filled: 2 }, LIST[2]]
    expect(filterDocuments(list, '', 'healed', true).map((s) => s.id)).toEqual(['a'])
    expect(filterDocuments(list, '', 'filled', true).map((s) => s.id)).toEqual(['b'])
  })
  it('filters to documents the agent is still working on', () => {
    const list = [{ ...LIST[0], processing: 'running' as const }, LIST[1]]
    expect(filterDocuments(list, '', 'processing', true).map((s) => s.id)).toEqual(['a'])
  })
  it('filters to complete documents', () => {
    expect(filterDocuments(LIST, '', 'complete', true).map((s) => s.id)).toEqual(['c', 'a'])
  })
  it('sorts by date either way', () => {
    expect(filterDocuments(LIST, '', 'all', true).map((s) => s.id)).toEqual(['b', 'c', 'a'])
    expect(filterDocuments(LIST, '', 'all', false).map((s) => s.id)).toEqual(['a', 'c', 'b'])
  })
  it('does not call a document that is still being healed complete', () => {
    const queued = [{ ...mk('q', 'q.png', '2026-12-13T10:00:00Z', 0), processing: 'queued' as const }]
    expect(filterDocuments(queued, '', 'complete', true)).toEqual([])
  })
})

describe('LibraryPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(api.listDocuments).mockResolvedValue(LIST)
    vi.mocked(api.getStats).mockResolvedValue({ documents: 3, verified: 15, healed: 0, filled: 0, not_recoverable: 2 })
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
    await userEvent.click(screen.getByRole('button', { name: 'Complete' }))
    expect(names()).toEqual(['Zeta.pdf', 'acme-invoice.png'])
    expect(screen.getByRole('button', { name: 'Complete' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('offers filters by the new statuses and none for review', async () => {
    show()
    await screen.findByRole('link', { name: 'Zeta.pdf' })
    const group = screen.getByRole('group', { name: 'Filter documents' })
    expect(within(group).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'All', 'Complete', 'Has auto-healed', 'Has filled', 'Has not recoverable', 'Processing',
    ])
    await userEvent.click(within(group).getByRole('button', { name: 'Has not recoverable' }))
    expect(names()).toEqual(['blurred-total.png'])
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
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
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
