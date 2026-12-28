import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentSummary, Verdict, VerdictSummary } from '../apitypes'
import { WorkspaceProvider } from '../workspace'
import { HistoryPage } from './HistoryPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), deleteDocument: vi.fn(), listAuthenticity: vi.fn(),
}))

const file = (id: string, day: string, processing: DocumentSummary['processing'] = 'done'): DocumentSummary => ({
  id, filename: `${id}.pdf`, created_at: `2026-12-${day}T06:00:00Z`, verified: 1, healed: 0, filled: 0, not_recoverable: 0, processing,
})
const result = (id: string, verdict: Verdict): VerdictSummary => ({ id, verdict, headline: '', risk_points: 10, analysed_at: '2026-12-28T06:00:00Z' })
const show = () => render(<WorkspaceProvider><HistoryPage /></WorkspaceProvider>)
const names = () => screen.queryAllByRole('link').map((l) => l.textContent).filter((t) => t?.includes('.pdf')).map((t) => t!.split('.pdf')[0])

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
  vi.mocked(api.listDocuments).mockResolvedValue([file('old', '01'), file('new', '20'), file('sheet', '10'), file('broken', '05', 'failed')])
  vi.mocked(api.listAuthenticity).mockResolvedValue([result('old', 'likely_genuine'), result('new', 'suspicious')])
})

describe('HistoryPage', () => {
  it('lists every invoice, newest first, and gives a result only to those that have one', async () => {
    show()
    expect(await screen.findByText('Suspicious', { selector: '.chip' })).toBeInTheDocument()
    expect(names()).toEqual(['new', 'sheet', 'broken', 'old'])
    expect(screen.getByText('Not checked for editing')).toBeInTheDocument()
    expect(screen.getByText('Could not be read')).toBeInTheDocument()
  })

  it('searches and filters', async () => {
    show()
    await screen.findByText('Suspicious', { selector: '.chip' })
    await userEvent.selectOptions(screen.getByLabelText('Show'), 'Likely genuine')
    expect(names()).toEqual(['old'])
    await userEvent.type(screen.getByLabelText('Search by file name'), 'zzz')
    expect(screen.getByText(/No invoice matches/)).toBeInTheDocument()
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
    expect(await screen.findByRole('link', { name: 'Check Your Invoice' })).toHaveAttribute('href', '#/upload')
  })
})
