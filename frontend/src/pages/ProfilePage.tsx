import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { getProfile, getSession, saveProfile, signOut } from '../api'
import type { Profile, Session } from '../apitypes'
import { GoogleMark } from '../components/Icons'
import { plural } from '../lib/fields'
import { longMonth } from '../lib/money'
import { useToast } from '../toast-context'
import { useWorkspace } from '../workspace-context'

const EMPTY: Profile = { name: '', gstin: null, currency: 'INR', year_start_month: 4 }
const CURRENCIES = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD', 'AUD', 'CAD']
const OUTCOMES: Record<string, string> = {
  failed: 'Google sign-in did not finish. Try again.',
  cancelled: 'Sign-in was cancelled. Nothing changed.',
}

// What the server says about the sign-in it just ended (?signin=failed), read once and taken out of the address.
function takeOutcome(): string | null {
  const outcome = new URLSearchParams(window.location.search).get('signin')
  if (outcome === null) return null
  window.history.replaceState(null, '', window.location.pathname + window.location.hash)
  return OUTCOMES[outcome] ?? null
}

function Account({ session, reading, onSignOut, onCheck }: { session: Session; reading: number; onSignOut: () => Promise<void>; onCheck: () => Promise<void> }) {
  if (session.signed_in) {
    return (
      <>
        <p>Signed in{session.email && <> as <strong>{session.email}</strong></>}. Your invoices are in your account: sign in on another device to see them there.</p>
        <button type="button" className="btn btn-secondary" onClick={() => void onSignOut()}>Sign out</button>
      </>
    )
  }
  if (!session.available || !session.sign_in_url) {
    return <p>Sign-in is not set up on this server. Your invoices stay in this browser, and clearing its cookies ends your access to them.</p>
  }
  if (reading > 0) {
    return (
      <>
        <p>{plural(reading, 'invoice')} {reading === 1 ? 'is' : 'are'} still being read and would stay behind in this browser. Sign in when that is done.</p>
        <button type="button" className="btn btn-secondary" onClick={() => void onCheck()}>Check again</button>
      </>
    )
  }
  return (
    <>
      <p>
        Without an account, your invoices can only be opened in this browser. When you sign in, the invoices already read in
        this browser move into your account, and you can open them on any device.
      </p>
      <a className="btn btn-secondary btn-google" href={session.sign_in_url}><GoogleMark /> Sign in with Google</a>
      <p className="muted-text account-note">VERIX receives your e-mail address and nothing else from your Google account.</p>
    </>
  )
}

export function ProfilePage() {
  const { refresh, summaries } = useWorkspace()
  const reading = summaries.filter((s) => s.processing === 'queued' || s.processing === 'running').length
  const toast = useToast()
  const [outcome] = useState(takeOutcome)
  const [session, setSession] = useState<Session | null>(null)
  const [form, setForm] = useState<Profile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    let live = true
    Promise.all([getSession(), getProfile()])
      .then(([s, p]) => {
        if (!live) return
        setSession(s)
        setForm(p ?? EMPTY)
      })
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : 'Could not load your profile.'))
    return () => {
      live = false
    }
  }, [])

  const change = (patch: Partial<Profile>) => {
    setForm((f) => f && { ...f, ...patch })
    setError(null)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!form || saving) return
    if (!form.name.trim()) return setError('Enter the name of your business.')
    setSaving(true)
    try {
      setForm(await saveProfile({ ...form, gstin: form.gstin?.trim() || null }))
      toast('Business profile saved.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your profile.')
    } finally {
      setSaving(false)
    }
  }

  async function leave() {
    try {
      await signOut()
      setSession(await getSession())
      setForm((await getProfile()) ?? EMPTY)
      await refresh()
      toast('Signed out in this browser.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign out.')
    }
  }

  return (
    <>
      <header className="page-head">
        <h1>Business profile</h1>
        <p className="muted-text">Who you are, so VERIX can tell your sales from your purchases and add them up by your financial year.</p>
      </header>
      {outcome && <p role="alert" className="form-error">{outcome}</p>}
      {session === null && !error && <p className="muted-text">Loading your profile.</p>}
      {session && (
        <section className="panel settings account" aria-labelledby="account-title">
          <h2 id="account-title">Account</h2>
          <Account session={session} reading={reading} onSignOut={leave} onCheck={refresh} />
        </section>
      )}
      {error && !form && <p role="alert" className="form-error">{error}</p>}
      {form && (
        <section className="panel settings" aria-labelledby="business-title">
          <h2 id="business-title">Your business</h2>
          <form className="settings-form" onSubmit={(e) => void submit(e)}>
            <label>
              Business name, as printed on your invoices
              <input className="input" type="text" maxLength={120} value={form.name} onChange={(e) => change({ name: e.target.value })} />
            </label>
            <label>
              GSTIN (optional)
              <input className="input mono" type="text" maxLength={15} spellCheck={false} autoComplete="off" value={form.gstin ?? ''} onChange={(e) => change({ gstin: e.target.value.toUpperCase() })} />
            </label>
            <label>
              Currency of your reports
              <select className="input" value={form.currency} onChange={(e) => change({ currency: e.target.value })}>
                {[...new Set([...CURRENCIES, form.currency])].map((c) => <option key={c}>{c}</option>)}
              </select>
            </label>
            <label>
              Your financial year starts in
              <select className="input" value={form.year_start_month} onChange={(e) => change({ year_start_month: Number(e.target.value) })}>
                {Array.from({ length: 12 }, (_, i) => (
                  <option key={i} value={i + 1}>{longMonth(`2000-${String(i + 1).padStart(2, '0')}`).split(' ')[0]}</option>
                ))}
              </select>
            </label>
            <div className="actions"><button type="submit" className="btn btn-primary" disabled={saving}>Save</button></div>
            {error && <p role="alert" className="form-error">{error}</p>}
          </form>
        </section>
      )}
    </>
  )
}
