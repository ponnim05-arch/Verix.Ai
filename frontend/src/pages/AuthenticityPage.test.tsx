import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentSummary, VerdictSummary } from '../apitypes'
import * as workspace from '../workspace-context'
import { AuthenticityPage } from './AuthenticityPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), listAuthenticity: vi.fn(),
}))
vi.mock('../workspace-context', () => ({ useWorkspace: vi.fn() }))

const file = (id: string): DocumentSummary => ({
  id, filename: `${id}.pdf`, created_at: '2026-12-28T06:00:00Z', verified: 1, healed: 0, filled: 0, not_recoverable: 0, processing: 'done',
})
const row = (id: string, verdict: VerdictSummary['verdict'], at: string): VerdictSummary => ({
  id, verdict, headline: `About ${id}`, risk_points: 10, analysed_at: at,
})

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(workspace.useWorkspace).mockReturnValue({ summaries: [file('a'), file('b')] } as ReturnType<typeof workspace.useWorkspace>)
})

describe('AuthenticityPage', () => {
  it('counts the results, lists the newest first and filters', async () => {
    vi.mocked(api.listAuthenticity).mockResolvedValue([
      row('a', 'likely_genuine', '2026-12-28T06:00:00Z'), row('b', 'suspicious', '2026-12-28T07:00:00Z'),
      row('deleted', 'suspicious', '2026-12-28T08:00:00Z'),
    ])
    render(<AuthenticityPage />)
    const table = await screen.findByRole('table')
    expect(within(table).getAllByRole('link').map((l) => l.textContent)).toEqual(['b.pdf', 'a.pdf'])
    await userEvent.click(screen.getByRole('button', { name: 'Likely genuine' }))
    expect(within(table).getAllByRole('link').map((l) => l.textContent)).toEqual(['a.pdf'])
    expect(screen.getByText(/does not prove who issued/)).toBeInTheDocument()
  })

  it('starts with a way to upload', async () => {
    vi.mocked(api.listAuthenticity).mockResolvedValue([])
    render(<AuthenticityPage />)
    expect(await screen.findByText('No invoice has been checked yet')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Analyse an invoice' })[0]).toHaveAttribute('href', '#/upload')
  })
})
