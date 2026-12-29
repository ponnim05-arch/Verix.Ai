import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { getServiceParts } from '../api'
import type { ServiceParts } from '../apitypes'
import {
  DEFAULT_MODELS,
  DEFAULT_SETTINGS,
  clearSettings,
  loadSettings,
  needsKey,
  saveSettings,
} from '../settings'
import type { Provider, VisionSettings } from '../settings'

const HEADER_SAFE = /^[\x21-\x7e]+$/

export function SettingsPage() {
  const [form, setForm] = useState<VisionSettings>(loadSettings)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  const change = (patch: Partial<VisionSettings>) => {
    setForm({ ...form, ...patch })
    setError(null)
    setSaved(false)
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const key = form.apiKey.trim()
    const model = form.model.trim()
    if (needsKey(form.provider)) {
      if (!key) return setError('An API key is required for this provider.')
      if (!HEADER_SAFE.test(key)) return setError('Keys use only letters, numbers and standard symbols, with no spaces.')
      if (model && !HEADER_SAFE.test(model)) return setError('The model name uses only letters, numbers and standard symbols.')
    }
    const next = needsKey(form.provider)
      ? { ...form, apiKey: key, model }
      : { ...form, apiKey: '', model: '' }
    if (!saveSettings(next)) return setError('This browser blocked saving settings.')
    setForm(next)
    setSaved(true)
  }

  function clear() {
    clearSettings()
    setForm(DEFAULT_SETTINGS)
    setError(null)
    setSaved(false)
  }

  const provider = form.provider
  return (
    <>
      <header className="page-head">
        <h1>Settings</h1>
        <p className="muted-text">
          Choose how VERIX reads damaged fields. Your key stays in this browser and is sent only with your own
          uploads. The server uses it for that request and does not store it.
        </p>
      </header>
      <section className="panel settings">
        <p className="settings-note">
          Open-weight vision models are the recommended choice: they can be inspected and self-hosted. The defaults are
          Qwen on OpenRouter and Nemotron on NVIDIA. Without a vision provider, fields that need a second look are marked not recoverable.
        </p>
        <form onSubmit={submit} className="settings-form">
          <label>
            Vision provider
            <select
              className="input"
              value={provider}
              // a key belongs to one provider: never carry it (or its model) over to another
              onChange={(e) => change({ provider: e.target.value as Provider, apiKey: '', model: '' })}
            >
              <option value="server">Use the server's setting</option>
              <option value="none">Off (damaged fields are marked not recoverable)</option>
              <option value="openrouter">OpenRouter (my key)</option>
              <option value="nvidia">NVIDIA (my key)</option>
            </select>
          </label>
          {needsKey(provider) && (
            <>
              <label>
                API key
                <input
                  className="input mono"
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  value={form.apiKey}
                  onChange={(e) => change({ apiKey: e.target.value })}
                />
              </label>
              <label>
                Model (optional)
                <input
                  className="input mono"
                  type="text"
                  spellCheck={false}
                  placeholder={DEFAULT_MODELS[provider as 'openrouter' | 'nvidia']}
                  value={form.model}
                  onChange={(e) => change({ model: e.target.value })}
                />
              </label>
            </>
          )}
          <div className="actions">
            <button type="submit" className="btn btn-primary">Save</button>
            <button type="button" className="btn btn-secondary" onClick={clear}>Clear</button>
          </div>
          {error && <p role="alert" className="form-error">{error}</p>}
          {saved && <p role="status" className="form-ok">Settings saved in this browser.</p>}
        </form>
      </section>
      <Parts />
    </>
  )
}

const PARTS: { key: keyof ServiceParts; name: string; without: string }[] = [
  { key: 'ai_model', name: 'AI model for edited pictures', without: 'Photos and scans are checked by the other tests only, and are never called genuine.' },
  { key: 'gst_register', name: 'GST register', without: 'Only the form and the check character of a GSTIN are tested, not whether it is registered.' },
  { key: 'portal_key', name: 'Key of the e-invoice portal', without: 'The QR code is compared with the page, but its signature is not verified.' },
  { key: 'signer_roots', name: 'Authorities for digital signatures', without: 'A signature is tested for changes, but not for who the signer is.' },
]

// What this server really has. Read from the server, so the page cannot promise a check that is not there.
function Parts() {
  const [parts, setParts] = useState<ServiceParts | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let live = true
    getServiceParts().then((p) => live && setParts(p)).catch(() => live && setFailed(true))
    return () => { live = false }
  }, [])
  return (
    <section className="panel settings" aria-labelledby="parts-title">
      <h2 id="parts-title">Checks that need extra setup</h2>
      <p className="muted-text">All other checks always run. Whoever runs this server can switch these on; the README file explains how.</p>
      {failed && <p role="alert" className="form-error">The server did not say which of them it has.</p>}
      {parts && (
        <ul className="parts">
          {PARTS.map((p) => <li key={p.key}><strong>{p.name}</strong><span>{parts[p.key] ? 'Ready' : 'Not set up'}</span>{!parts[p.key] && <p>{p.without}</p>}</li>)}
        </ul>
      )}
    </section>
  )
}
