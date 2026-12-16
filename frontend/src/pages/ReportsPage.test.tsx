import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { WorkspaceProvider } from '../workspace'
import { ReportsPage } from './ReportsPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), getDocument: vi.fn(), deleteAll: vi.fn(),
}))

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.listDocuments).mockResolvedValue([
    { id: 'a', filename: 'a.png', created_at: '2026-12-15T10:00:00Z', verified: 4, healed: 1, filled: 0, not_recoverable: 0, processing: 'done' },
  ])
  vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 4, healed: 1, filled: 0, not_recoverable: 0 })
})

const show = () => render(<WorkspaceProvider><ReportsPage /></WorkspaceProvider>)

describe('ReportsPage', () => {
  it('shows totals, a bar per document and the download links', async () => {
    show()
    expect(await screen.findByRole('img', { name: '4 verified, 1 auto-healed, 0 filled, 0 not recoverable' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Download CSV' })).toHaveAttribute('href', '/api/export?format=csv')
    expect(screen.getByRole('link', { name: 'Download JSON' })).toHaveAttribute('href', '/api/export?format=json')
    expect(screen.getByText('Fields read').nextSibling).toHaveTextContent('5')
  })

  it('offers a PDF next to CSV and JSON, and one report link set per document', async () => {
    show()
    expect(await screen.findByRole('link', { name: 'Download PDF' })).toHaveAttribute('href', '/api/export?format=pdf')
    const row = screen.getByRole('link', { name: 'a.png' }).closest('li') as HTMLElement
    expect(within(row).getByRole('link', { name: /PDF report/ })).toHaveAttribute('href', '/api/documents/a/export?format=pdf')
    expect(within(row).getByRole('link', { name: /JSON/ })).toHaveAttribute('href', '/api/documents/a/export?format=json')
    expect(within(row).getByRole('link', { name: /CSV/ })).toHaveAttribute('href', '/api/documents/a/export?format=csv')
    expect(screen.getByText(/PDF reports are generated when you ask for them/)).toBeInTheDocument()
  })

  it('summarises verification from real figures, with the overall outcome', async () => {
    show()
    const section = await screen.findByRole('region', { name: 'Verification summary' })
    expect(within(section).getByText('Complete', { selector: '.chip' })).toBeInTheDocument()
    expect(within(section).getByText(/1 of 1 document has no field left unrecovered/)).toBeInTheDocument()
    expect(within(section).getByText(/5 fields read: 4 verified, 1 auto-healed, 0 filled, 0 not recoverable/)).toBeInTheDocument()
    expect(within(section).queryByText(/Failed checks/i, { selector: 'dt' })).not.toBeInTheDocument()
  })

  it('breaks the open fields down from the stored counts, and keeps filled values apart from verified', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([{ id: 'b', filename: 'b.png', created_at: '2026-12-15T10:00:00Z', verified: 1, healed: 0, filled: 2, not_recoverable: 3, processing: 'done' }])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 1, healed: 0, filled: 2, not_recoverable: 3 })
    show()
    const section = await screen.findByRole('region', { name: 'Verification summary' })
    expect(within(section).getByText('Partial', { selector: '.chip' })).toBeInTheDocument()
    const item = (name: string) => within(section).getByText(name, { selector: 'dt' }).nextElementSibling
    expect(item('Filled (calculated or from history)')).toHaveTextContent('2')
    expect(item('Not recoverable')).toHaveTextContent('3')
  })

  it('says what the reports contain: completed data, with derived and history values labelled', async () => {
    show()
    const note = await screen.findByText(/completed data/i)
    expect(note).toHaveTextContent(/JSON/)
    expect(note).toHaveTextContent(/PDF/)
    expect(note).toHaveTextContent(/derived/i)
    expect(note).toHaveTextContent(/filled from history/i)
    expect(screen.queryByText(/review/i)).not.toBeInTheDocument()
  })

  it('states the encryption and workspace scoping plainly', async () => {
    show()
    expect(await screen.findByText(/AES-256-GCM/)).toBeInTheDocument()
    expect(screen.getByText(/this browser's workspace/)).toBeInTheDocument()
  })

  it('deletes everything only after DELETE is typed', async () => {
    vi.mocked(api.deleteAll).mockResolvedValue({ deleted: 1 })
    show()
    const button = await screen.findByRole('button', { name: 'Delete all my data' })
    expect(button).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Type DELETE to confirm'), 'delete')
    expect(button).toBeDisabled()
    await userEvent.clear(screen.getByLabelText('Type DELETE to confirm'))
    await userEvent.type(screen.getByLabelText('Type DELETE to confirm'), 'DELETE')
    expect(button).toBeEnabled()
    await userEvent.click(button)
    await waitFor(() => expect(api.deleteAll).toHaveBeenCalledTimes(1))
  })
})
