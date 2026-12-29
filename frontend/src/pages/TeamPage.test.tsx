import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountProvider } from '../account'
import * as api from '../api'
import type { Role, Session, Team } from '../apitypes'
import { WorkspaceContext } from '../workspace-context'
import { TeamPage } from './TeamPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), getSession: vi.fn(), getTeam: vi.fn(), signOut: vi.fn(), createTeam: vi.fn(), answerInvitation: vi.fn(),
  inviteMember: vi.fn(), changeRole: vi.fn(), removeMember: vi.fn(), chooseSpace: vi.fn(),
}))

const session = (over: Partial<Session> = {}): Session => ({ available: true, signed_in: false, email: null, sign_in_url: 'https://verix.example/api/session/google', ...over })
const ME = 'owner@example.com'
const signedIn = session({ signed_in: true, email: ME })
const team = (over: Partial<Team> = {}): Team => ({
  signed_in: true, email: ME, roles: { administrator: 'Administrator', reviewer: 'Reviewer', employee: 'Employee' }, space: 'personal', organization: null, ...over,
})
const member = (email: string, role: Role, state: 'invited' | 'active' = 'active') => ({ email, role, state, since: '2026-12-01T00:00:00Z', invited_by: ME })
const acme = (role: Role): Team => team({
  space: 'organization', organization: { name: 'Acme', role, state: 'active', invited_by: ME, members: [member(ME, role), member('ravi@example.com', 'reviewer', 'invited')] },
})
const refresh = vi.fn()
const show = (summaries: object[] = []) => render(
  <WorkspaceContext.Provider value={{ loaded: true, error: null, stats: null, summaries: summaries as never, refresh }}><AccountProvider><TeamPage /></AccountProvider></WorkspaceContext.Provider>,
)

beforeEach(() => {
  vi.resetAllMocks()
  refresh.mockResolvedValue(undefined)
  window.history.replaceState(null, '', '/#/team')
  vi.mocked(api.getSession).mockResolvedValue(session())
  vi.mocked(api.getTeam).mockResolvedValue(team({ signed_in: false, email: null }))
})

describe('account', () => {
  it('offers Google sign-in and says what happens to the invoices in this browser', async () => {
    show()
    expect(await screen.findByRole('link', { name: 'Sign in with Google' })).toHaveAttribute('href', 'https://verix.example/api/session/google')
    expect(screen.getByText(/move into your account/)).toBeInTheDocument()
  })

  it('asks to wait while an invoice is still being read, because that one would stay behind', async () => {
    show([{ id: 'a', processing: 'running' }])
    expect(await screen.findByText(/1 invoice is still being read/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Sign in with Google' })).not.toBeInTheDocument()
    expect(refresh).toHaveBeenCalled() // the page looks again rather than trust an old list
  })

  it('says plainly when the server has no sign-in, and offers nothing that would not work', async () => {
    vi.mocked(api.getSession).mockResolvedValue(session({ available: false, sign_in_url: null }))
    show()
    expect(await screen.findByText(/Sign-in is not set up on this server/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Google/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('shows who is signed in and signs out', async () => {
    vi.mocked(api.getSession).mockResolvedValueOnce(signedIn).mockResolvedValue(session())
    show()
    expect(await screen.findByText(ME)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(api.signOut).toHaveBeenCalled()
    expect(await screen.findByRole('link', { name: 'Sign in with Google' })).toBeInTheDocument()
  })

  it.each([['failed', /did not finish/], ['cancelled', /cancelled/]])('explains a sign-in that %s once, and cleans the address', async (outcome, text) => {
    window.history.replaceState(null, '', `/?signin=${outcome}#/team`)
    show()
    expect(screen.getByRole('alert')).toHaveTextContent(text)
    expect(window.location.search).toBe('')
    expect(window.location.hash).toBe('#/team')
    await screen.findByRole('heading', { name: 'Your account' })
  })

  it('shows nothing for an outcome it does not know', async () => {
    window.history.replaceState(null, '', '/?signin=<b>hi</b>#/team')
    show()
    await screen.findByRole('heading', { name: 'Your account' })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('organization', () => {
  beforeEach(() => vi.mocked(api.getSession).mockResolvedValue(signedIn))

  it('creates one', async () => {
    vi.mocked(api.getTeam).mockResolvedValueOnce(team()).mockResolvedValue(acme('administrator'))
    vi.mocked(api.createTeam).mockResolvedValue(acme('administrator'))
    show()
    await userEvent.type(await screen.findByLabelText('Name of your organization'), 'Acme')
    await userEvent.click(screen.getByRole('button', { name: 'Create organization' }))
    expect(await screen.findByRole('heading', { name: 'Acme' })).toBeInTheDocument()
    expect(api.createTeam).toHaveBeenCalledWith('Acme')
  })

  it('lets an administrator invite, change a role and remove, after asking', async () => {
    vi.mocked(api.getTeam).mockResolvedValue(acme('administrator'))
    for (const f of [api.inviteMember, api.changeRole, api.removeMember]) vi.mocked(f).mockResolvedValue(acme('administrator'))
    show()
    await userEvent.type(await screen.findByLabelText('Invite by e-mail'), 'mala@example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }))
    expect(api.inviteMember).toHaveBeenCalledWith('mala@example.com', 'employee')
    await userEvent.selectOptions(screen.getByLabelText('Role of ravi@example.com'), 'Employee')
    expect(api.changeRole).toHaveBeenCalledWith('ravi@example.com', 'employee')
    await userEvent.click(screen.getByRole('button', { name: 'Remove ravi@example.com' }))
    expect(api.removeMember).not.toHaveBeenCalled()
    await userEvent.click(within(screen.getByRole('group', { name: /Remove ravi/ })).getByRole('button', { name: 'Remove' }))
    expect(api.removeMember).toHaveBeenCalledWith('ravi@example.com')
  })

  it('gives an employee nothing to manage', async () => {
    vi.mocked(api.getTeam).mockResolvedValue(acme('employee'))
    show()
    expect(await screen.findByRole('button', { name: 'Leave' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Invite by e-mail')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Audit trail' })).not.toBeInTheDocument()
  })

  it('joins only after the invited person accepts, and shows the server’s reason when something fails', async () => {
    const invited = team({ organization: { name: 'Acme', role: 'reviewer', state: 'invited', invited_by: 'boss@example.com', members: [] } })
    vi.mocked(api.getTeam).mockResolvedValue(invited)
    vi.mocked(api.answerInvitation).mockRejectedValue(new api.ApiError('You already belong to an organization.', 409))
    show()
    expect(await screen.findByText(/boss@example.com invited you as/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Accept' }))
    expect(api.answerInvitation).toHaveBeenCalledWith(true)
    expect(await screen.findByRole('alert')).toHaveTextContent('You already belong to an organization.')
  })
})
