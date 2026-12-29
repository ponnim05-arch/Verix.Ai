import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useAccount } from '../account-context'
import { answerInvitation, changeRole, chooseSpace, createTeam, inviteMember, removeMember, signOut } from '../api'
import type { Role, Team } from '../apitypes'
import { Account } from '../components/Account'
import { ConfirmAction } from '../components/ConfirmAction'
import { Link } from '../components/Link'
import { useToast } from '../toast-context'
import { useWorkspace } from '../workspace-context'

const OUTCOMES: Record<string, string> = {
  failed: 'Google sign-in did not finish. Try again.',
  cancelled: 'Sign-in was cancelled. Nothing changed.',
}
const MAY: [Role, string][] = [
  ['administrator', 'invites people, sets roles, sees and decides on every invoice, and deletes invoices.'],
  ['reviewer', 'sees every invoice and decides on those that other people sent.'],
  ['employee', 'checks invoices, sees only their own, and can send them for review.'],
]

// What the server says about the sign-in it just ended (?signin=failed), read once and taken out of the address.
function takeOutcome(): string | null {
  const outcome = new URLSearchParams(window.location.search).get('signin')
  if (outcome === null) return null
  window.history.replaceState(null, '', window.location.pathname + window.location.hash)
  return OUTCOMES[outcome] ?? null
}

export function TeamPage() {
  const { session, team, error, refresh, setTeam } = useAccount()
  const workspace = useWorkspace()
  const toast = useToast()
  const [outcome] = useState(takeOutcome)
  const [problem, setProblem] = useState<string | null>(null)
  const reload = workspace.refresh
  useEffect(() => { void reload() }, [reload]) // an old list could hide an invoice that is still being read
  const reading = workspace.summaries.filter((s) => s.processing === 'queued' || s.processing === 'running').length

  // Runs one change and shows what the server answered. The invoices are loaded again because the workspace may be another one now.
  async function change(work: () => Promise<Team | void>, done: string): Promise<boolean> {
    setProblem(null)
    try {
      const next = await work()
      if (next) setTeam(next)
      await Promise.all([refresh(), workspace.refresh()])
      toast(done)
      return true
    } catch (e) {
      setProblem(e instanceof Error ? e.message : 'That did not work.')
      return false
    }
  }

  const org = team?.organization
  return (
    <div className="narrow team">
      <header className="page-head"><h1>Account and organization</h1><p className="lead">Work alone, or check invoices together with your colleagues.</p></header>
      {outcome && <p role="alert" className="form-error">{outcome}</p>}
      {error && <p role="alert" className="form-error">{error}</p>}
      {problem && <p role="alert" className="form-error">{problem}</p>}
      {!session && !error && <p className="muted-text" role="status">Loading your account.</p>}
      {session && (
        <section className="card account" aria-labelledby="account-title">
          <h2 id="account-title">Your account</h2>
          <Account session={session} reading={reading} onSignOut={async () => { await change(signOut, 'Signed out in this browser.') }} onCheck={workspace.refresh} />
        </section>
      )}
      {session && team && (
        <section className="card" aria-labelledby="org-title">
          <h2 id="org-title">{org ? org.name : 'Organization'}</h2>
          {!org && (team.signed_in ? <Create onCreate={(name) => change(() => createTeam(name), 'Organization created.')} /> : (
            <p>{session.available ? 'Sign in first. ' : 'This needs sign-in, because an organization has to know who its members are. '}Then you can create an organization, invite colleagues and give each of them a role.</p>
          ))}
          {org?.state === 'invited' && (
            <>
              <p>{org.invited_by} invited you as <strong>{team.roles[org.role].toLowerCase()}</strong>. Your own invoices stay in your own workspace.</p>
              <div className="actions">
                <button type="button" className="btn btn-primary" onClick={() => void change(() => answerInvitation(true), `You joined ${org.name}.`)}>Accept</button>
                <button type="button" className="btn btn-secondary" onClick={() => void change(() => answerInvitation(false), 'Invitation declined.')}>Decline</button>
              </div>
            </>
          )}
          {org?.state === 'active' && <Members team={team} org={org} change={change} />}
        </section>
      )}
      <section className="card" aria-labelledby="roles-title">
        <h2 id="roles-title">What each role may do</h2>
        <dl className="roles">{MAY.map(([role, text]) => <div key={role}><dt>{role[0].toUpperCase() + role.slice(1)}</dt><dd>{text}</dd></div>)}</dl>
        <p className="card-note">A reviewer cannot decide on an invoice they sent themselves. Every decision is written to the audit trail.</p>
      </section>
    </div>
  )
}

function Create({ onCreate }: { onCreate: (name: string) => Promise<boolean> }) {
  const [name, setName] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (name.trim().length >= 2) void onCreate(name.trim())
  }
  return (
    <form className="inline-form" onSubmit={submit}>
      <label>Name of your organization<input className="input" required minLength={2} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <button type="submit" className="btn btn-primary">Create organization</button>
    </form>
  )
}

function Members({ team, org, change }: { team: Team; org: NonNullable<Team['organization']>; change: (work: () => Promise<Team | void>, done: string) => Promise<boolean> }) {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('employee')
  const admin = org.role === 'administrator'
  const shared = team.space === 'organization'
  const roles = Object.keys(team.roles) as Role[]
  async function invite(e: FormEvent) {
    e.preventDefault()
    if (await change(() => inviteMember(email.trim(), role), `${email.trim()} was invited.`)) setEmail('')
  }
  return (
    <>
      <p>Your role here: <strong>{team.roles[org.role]}</strong>. You are working in <strong>{shared ? 'the organization’s workspace' : 'your own workspace'}</strong>.</p>
      <div className="actions">
        <button type="button" className="btn btn-secondary" onClick={() => void change(() => chooseSpace(shared ? 'personal' : 'organization'), shared ? 'Now in your own workspace.' : `Now in ${org.name}.`)}>
          {shared ? 'Switch to my own workspace' : `Switch to ${org.name}`}
        </button>
        {org.role !== 'employee' && shared && <Link to={{ name: 'audit' }} className="btn btn-secondary">Audit trail</Link>}
      </div>
      <h3>{org.role === 'employee' ? 'You and your administrators' : 'People'}</h3>
      <ul className="members">
        {org.members.map((m) => (
          <li key={m.email}>
            <span className="member-name">{m.email}{m.state === 'invited' && <small>Invited, not joined yet</small>}</span>
            {admin && m.email !== team.email ? (
              <select className="input" aria-label={`Role of ${m.email}`} value={m.role} onChange={(e) => void change(() => changeRole(m.email, e.target.value as Role), 'Role changed.')}>
                {roles.map((r) => <option key={r} value={r}>{team.roles[r]}</option>)}
              </select>
            ) : <span className="muted-text">{team.roles[m.role]}</span>}
            {m.email === team.email
              ? <ConfirmAction label="Leave" question={`Leave ${org.name}?`} confirmLabel="Leave" onConfirm={async () => { await change(async () => { await removeMember(m.email) }, 'You left the organization.') }} />
              : admin && <ConfirmAction label="Remove" ariaLabel={`Remove ${m.email}`} question={`Remove ${m.email}?`} confirmLabel="Remove" onConfirm={async () => { await change(() => removeMember(m.email), `${m.email} was removed.`) }} />}
          </li>
        ))}
      </ul>
      {admin && (
        <form className="inline-form" onSubmit={(e) => void invite(e)}>
          <label>Invite by e-mail<input className="input" type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label>Role<select className="input" value={role} onChange={(e) => setRole(e.target.value as Role)}>{roles.map((r) => <option key={r} value={r}>{team.roles[r]}</option>)}</select></label>
          <button type="submit" className="btn btn-primary">Invite</button>
          <p className="muted-text">VERIX sends no e-mail. Tell your colleague to sign in with this Google address and accept the invitation on this page.</p>
        </form>
      )}
    </>
  )
}
