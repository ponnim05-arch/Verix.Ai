import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentSummary } from '../apitypes'
import { row } from '../test-authenticity'
import { WorkspaceProvider } from '../workspace'
import { DashboardPage } from './DashboardPage'

vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), listDocuments: vi.fn(), getStats: vi.fn(), listAuthenticity: vi.fn() }))

const file = (id: string, day: string, processing: DocumentSummary['processing'] = 'done'): DocumentSummary => ({
  id, filename: `${id}.pdf`, created_at: `2026-12-${day}T06:00:00Z`, verified: 1, healed: 0, filled: 0, not_recoverable: 0, processing,
})
const show = () => render(<WorkspaceProvider><DashboardPage /></WorkspaceProvider>)
const total = () => document.querySelector('.dash-total')!.textContent

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
  vi.mocked(api.listDocuments).mockResolvedValue([file('a', '01'), file('b', '02'), file('c', '03'), file('broken', '04', 'failed')])
  vi.mocked(api.listAuthenticity).mockResolvedValue([row('a', 'likely_genuine'), row('b', 'potentially_forged', { review: 'waiting' }), row('c', 'likely_genuine')])
})

it('counts only invoices that have a result', async () => {
  show()
  expect(await screen.findByRole('button', { name: /Likely Genuine 2 67%/ })).toBeInTheDocument()
  expect(total()).toBe('3 invoices analyzed')
  expect(screen.getByRole('button', { name: /AI-Generated.* 0 0%/ })).toBeDisabled()
  expect(screen.getByRole('listitem', { name: '2 Dec: 1 checked, 1 flagged' })).toBeInTheDocument()
  expect(screen.getByRole('listitem', { name: '1 Dec: 1 checked, 0 flagged' })).toBeInTheDocument()
  const waiting = screen.getByRole('heading', { name: 'Waiting for review' }).closest('section')!
  expect(within(waiting).getAllByRole('link').map((l) => l.textContent)).toEqual(['b.pdf'])
})

it('follows the filters', async () => {
  show()
  await userEvent.click(await screen.findByRole('button', { name: /^Edited/ }))
  expect(total()).toBe('1 invoice analyzed')
  await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
  await userEvent.type(screen.getByLabelText('Search by invoice number or file name'), 'zzz')
  expect(screen.getByText(/No invoice matches/)).toBeInTheDocument()
})

it('shows no numbers at all when there is nothing to count, or when the results are missing', async () => {
  vi.mocked(api.listAuthenticity).mockResolvedValue([])
  const first = show()
  expect(await screen.findByText('No invoices yet')).toBeInTheDocument()
  expect(document.querySelector('.dash-total')).toBeNull()
  first.unmount()
  vi.mocked(api.listAuthenticity).mockRejectedValue(new Error('down'))
  show()
  expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
  expect(document.querySelector('.dash-total')).toBeNull()
})
