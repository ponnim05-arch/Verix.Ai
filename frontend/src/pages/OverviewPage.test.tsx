import { render, screen, within } from '@testing-library/react'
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
    expect(sentence).toHaveTextContent('1 document checked, 8 fields read.')
    expect(screen.getByRole('img', { name: '4 verified, 1 auto-healed, 1 filled, 2 not recoverable' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Review/ })).not.toBeInTheDocument()
  })

  it('shows the three counts that matter after verified: auto-healed, filled and not recoverable', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 3, verified: 12, healed: 4, filled: 3, not_recoverable: 2 })
    show()
    const figures = await screen.findByRole('group', { name: 'Field totals' })
    const count = (label: string) => within(figures).getByText(label, { selector: 'dt' }).nextElementSibling!.textContent
    expect(count('Verified')).toBe('12')
    expect(count('Auto-healed')).toBe('4')
    expect(count('Filled')).toBe('3')
    expect(count('Not recoverable')).toBe('2')
    expect(screen.queryByText(/needs rev/i)).not.toBeInTheDocument()
  })

  it('has no review link and explains the autonomous steps', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 1, healed: 0, filled: 0, not_recoverable: 0 })
    show()
    await screen.findByText(/document checked/)
    expect(screen.queryByRole('link', { name: /review/i })).not.toBeInTheDocument()
    expect(screen.getByText(/never guesses a value/i)).toBeInTheDocument()
  })
})
