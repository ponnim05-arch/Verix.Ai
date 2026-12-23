import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { Session } from '../apitypes'
import { WorkspaceContext } from '../workspace-context'
import { ProfilePage } from './ProfilePage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), getSession: vi.fn(), getProfile: vi.fn(), saveProfile: vi.fn(), signOut: vi.fn(),
}))

const session = (over: Partial<Session> = {}): Session => ({ available: true, signed_in: false, email: null, sign_in_url: 'https://verix.example/api/session/google', ...over })

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/#/profile')
  vi.mocked(api.getSession).mockResolvedValue(session())
  vi.mocked(api.getProfile).mockResolvedValue(null)
  vi.mocked(api.saveProfile).mockImplementation(async (p) => p)
})

describe('account', () => {
  it('offers Google sign-in and says what happens to the invoices in this browser', async () => {
    render(<ProfilePage />)
    expect(await screen.findByRole('link', { name: 'Sign in with Google' })).toHaveAttribute('href', 'https://verix.example/api/session/google')
    expect(screen.getByText(/move into your account/)).toBeInTheDocument()
  })

  it('asks to wait while an invoice is still being read, because that one would stay behind', async () => {
    const busy = { id: 'a', filename: 'a.png', created_at: '', verified: 0, healed: 0, filled: 0, not_recoverable: 0, processing: 'running' as const }
    const refresh = vi.fn().mockResolvedValue(undefined)
    render(<WorkspaceContext.Provider value={{ loaded: true, error: null, stats: null, summaries: [busy], refresh }}><ProfilePage /></WorkspaceContext.Provider>)
    expect(await screen.findByText(/1 invoice is still being read/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Sign in with Google' })).not.toBeInTheDocument()
    expect(refresh).toHaveBeenCalled() // the page looks again rather than trust an old list
  })

  it('says plainly when the server has no sign-in', async () => {
    vi.mocked(api.getSession).mockResolvedValue(session({ available: false, sign_in_url: null }))
    render(<ProfilePage />)
    expect(await screen.findByText(/Sign-in is not set up on this server/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Google/ })).not.toBeInTheDocument()
  })

  it('shows who is signed in and signs out', async () => {
    vi.mocked(api.getSession).mockResolvedValueOnce(session({ signed_in: true, email: 'owner@example.com' })).mockResolvedValue(session())
    render(<ProfilePage />)
    expect(await screen.findByText('owner@example.com')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(api.signOut).toHaveBeenCalled()
    expect(await screen.findByRole('link', { name: 'Sign in with Google' })).toBeInTheDocument()
  })

  it.each([['failed', /did not finish/], ['cancelled', /cancelled/]])('explains a sign-in that %s once, and cleans the address', async (outcome, text) => {
    window.history.replaceState(null, '', `/?signin=${outcome}#/profile`)
    render(<ProfilePage />)
    expect(screen.getByRole('alert')).toHaveTextContent(text)
    expect(window.location.search).toBe('')
    expect(window.location.hash).toBe('#/profile')
    await screen.findByLabelText(/Business name/)
  })

  it('shows nothing for an outcome it does not know', async () => {
    window.history.replaceState(null, '', '/?signin=<b>hi</b>#/profile')
    render(<ProfilePage />)
    await screen.findByLabelText(/Business name/)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('business details', () => {
  it('starts with rupees and an April year, and saves what was entered', async () => {
    render(<ProfilePage />)
    await userEvent.type(await screen.findByLabelText(/Business name/), 'Asha Traders')
    await userEvent.type(screen.getByLabelText(/GSTIN/), '33aapfa0939f1zm')
    expect(screen.getByLabelText(/financial year/)).toHaveDisplayValue('April')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.saveProfile).toHaveBeenCalledWith({ name: 'Asha Traders', gstin: '33AAPFA0939F1ZM', currency: 'INR', year_start_month: 4 }))
  })

  it('asks for a name before sending anything', async () => {
    render(<ProfilePage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the name of your business.')
    expect(api.saveProfile).not.toHaveBeenCalled()
  })

  it("shows the server's reason when a GSTIN is refused and keeps what was typed", async () => {
    vi.mocked(api.getProfile).mockResolvedValue({ name: 'Asha', gstin: '1', currency: 'INR', year_start_month: 1 })
    vi.mocked(api.saveProfile).mockRejectedValue(new api.ApiError('That GSTIN is not valid. Check its 15 characters.', 422))
    render(<ProfilePage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That GSTIN is not valid')
    expect(screen.getByLabelText(/GSTIN/)).toHaveValue('1')
  })
})
