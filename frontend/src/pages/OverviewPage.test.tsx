import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { WorkspaceProvider } from '../workspace'
import { OverviewPage } from './OverviewPage'

vi.mock('../api')

const summary = (id: string, over = {}) => ({ id, filename: `${id}.png`, created_at: `2026-12-1${id.length}T10:00:00Z`, verified: 4, healed: 1, filled: 0, not_recoverable: 2, processing: 'done' as const, ...over })
function show() {
  return render(<WorkspaceProvider><OverviewPage /></WorkspaceProvider>)
}

describe('OverviewPage', () => {
  it('invites an empty workspace to upload', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
    show()
    expect(await screen.findByText('No invoices checked yet.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Check an invoice' })).toHaveAttribute('href', '#/upload')
    expect(screen.getByRole('link', { name: 'Try a sample' })).toBeInTheDocument()
  })

  it('states the totals from the stored counts', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 4, healed: 1, filled: 1, not_recoverable: 2 })
    show()
    const sentence = await screen.findByText(/documents? checked/)
    expect(sentence).toHaveTextContent('1 document checked, 4 fields verified, 1 auto-healed, 1 filled, 2 not recoverable.')
    expect(screen.getByRole('img', { name: '4 verified, 1 auto-healed, 1 filled, 2 not recoverable' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Review/ })).not.toBeInTheDocument()
  })
})
