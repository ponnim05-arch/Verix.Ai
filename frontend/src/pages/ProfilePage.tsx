import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { getProfile, saveProfile } from '../api'
import type { Profile } from '../apitypes'
import { Link } from '../components/Link'
import { longMonth } from '../lib/money'
import { useToast } from '../toast-context'

const EMPTY: Profile = { name: '', gstin: null, currency: 'INR', year_start_month: 4 }
const CURRENCIES = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD', 'AUD', 'CAD']

export function ProfilePage() {
  const toast = useToast()
  const [form, setForm] = useState<Profile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let live = true
    getProfile()
      .then((p) => live && setForm(p ?? EMPTY))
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

  return (
    <>
      <header className="page-head">
        <h1>Business profile</h1>
        <p className="muted-text">Who you are, so VERIX can tell your sales from your purchases and add them up by your financial year.</p>
      </header>
      {!form && !error && <p className="muted-text">Loading your profile.</p>}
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
      <p className="muted-text">Looking for sign-in or your colleagues? They are on the page <Link to={{ name: 'team' }} className="text-link">Account and organization</Link>.</p>
    </>
  )
}
