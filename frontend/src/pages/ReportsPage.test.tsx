import { render, screen, waitFor } from '@testing-library/react'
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
    { id: 'a', filename: 'a.png', created_at: '2026-12-15T10:00:00Z', verified: 4, recovered: 1, needs_review: 0 },
  ])
  vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 4, recovered: 1, needs_review: 0 })
})

const show = () => render(<WorkspaceProvider><ReportsPage /></WorkspaceProvider>)

describe('ReportsPage', () => {
  it('shows totals, a bar per document and the download links', async () => {
    show()
    expect(await screen.findByRole('img', { name: '4 verified, 1 recovered, 0 need review' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Download CSV' })).toHaveAttribute('href', '/api/export?format=csv')
    expect(screen.getByRole('link', { name: 'Download JSON' })).toHaveAttribute('href', '/api/export?format=json')
    expect(screen.getByText('Fields read').nextSibling).toHaveTextContent('5')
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
