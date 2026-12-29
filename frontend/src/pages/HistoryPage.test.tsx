import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { AccountContext } from '../account-context'
import type { DocumentSummary, Team } from '../apitypes'
import { row } from '../test-authenticity'
import { WorkspaceProvider } from '../workspace'
import { HistoryPage } from './HistoryPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), deleteDocument: vi.fn(), listAuthenticity: vi.fn(),
}))

const file = (id: string, day: string, processing: DocumentSummary['processing'] = 'done'): DocumentSummary => ({
  id, filename: `${id}.pdf`, created_at: `2026-12-${day}T06:00:00Z`, verified: 1, healed: 0, filled: 0, not_recoverable: 0, processing,
})
const show = () => render(<WorkspaceProvider><HistoryPage /></WorkspaceProvider>)
const names = () => screen.queryAllByRole('link').map((l) => l.textContent).filter((t) => t?.includes('.pdf')).map((t) => t!.split('.pdf')[0])

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
  vi.mocked(api.listDocuments).mockResolvedValue([file('old', '01'), file('new', '20'), file('sheet', '10'), file('broken', '05', 'failed')])
  vi.mocked(api.listAuthenticity).mockResolvedValue([row('old', 'likely_genuine', { number: 'INV-9' }), row('new', 'suspicious', { review: 'waiting' })])
})

describe('HistoryPage', () => {
  it('lists every invoice, newest first, and gives a result only to those that have one', async () => {
    show()
    expect(await screen.findByText('Suspicious', { selector: '.chip' })).toBeInTheDocument()
    expect(names()).toEqual(['new', 'sheet', 'broken', 'old'])
    expect(screen.getByText('Not checked for editing')).toBeInTheDocument()
    expect(screen.getByText('Could not be read')).toBeInTheDocument()
  })

  it('searches by number and file name, and filters', async () => {
    show()
    await screen.findByText('Suspicious', { selector: '.chip' })
    const search = screen.getByLabelText('Search by invoice number or file name')
    await userEvent.type(search, 'inv-9')
    expect(names()).toEqual(['old'])
    await userEvent.clear(search)
    await userEvent.selectOptions(screen.getByLabelText('Decision'), 'Waiting for review')
    expect(names()).toEqual(['new'])
    await userEvent.selectOptions(screen.getByLabelText('Result'), 'Likely Genuine')
    expect(screen.getByText(/No invoice matches/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(names()).toHaveLength(4)
  })

  it('offers no deleting to a member who may not', async () => {
    const team = { signed_in: true, email: 'e@x.in', roles: {}, space: 'organization', organization: { name: 'Acme', role: 'employee', state: 'active', invited_by: '', members: [] } } as unknown as Team
    render(<AccountContext.Provider value={{ session: null, team, error: null, refresh: async () => {}, setTeam: () => {} }}><WorkspaceProvider><HistoryPage /></WorkspaceProvider></AccountContext.Provider>)
    await screen.findByText('Suspicious', { selector: '.chip' })
    expect(screen.queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Report' })[0]).toHaveAttribute('href', '/api/documents/new/authenticity/report')
  })

  it('asks before deleting', async () => {
    vi.mocked(api.deleteDocument).mockResolvedValue(undefined)
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete new.pdf' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.deleteDocument).toHaveBeenCalledWith('new'))
  })

  it('says that the results are missing rather than showing invoices as unchecked', async () => {
    vi.mocked(api.listAuthenticity).mockRejectedValue(new Error('down'))
    show()
    expect(await screen.findByRole('alert')).toHaveTextContent('The results could not be loaded')
    expect(screen.queryByText('Not checked for editing')).not.toBeInTheDocument()
  })

  it('starts with a way to check an invoice', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    show()
    expect(await screen.findByRole('link', { name: 'Check an Invoice' })).toHaveAttribute('href', '#/upload')
  })
})
