import { useId, useState } from 'react'
import type { FormEvent } from 'react'

// The most destructive action in the app: a person has to type the word.
export function DeleteAll({ onDelete }: { onDelete: () => Promise<void> }) {
  const id = useId()
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (typed !== 'DELETE' || busy) return
    setBusy(true)
    setError(null)
    try {
      await onDelete()
      setTyped('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete your data.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="danger-zone" onSubmit={submit}>
      <h3>Delete all my data</h3>
      <p className="muted-text">Removes every document, result and page image in this workspace, and your business profile. This cannot be undone.</p>
      <div className="confirm-inline">
        <label htmlFor={id} className="visually-hidden">Type DELETE to confirm</label>
        <input id={id} className="input mono" value={typed} autoComplete="off" spellCheck={false} placeholder="Type DELETE to confirm" onChange={(e) => setTyped(e.target.value)} />
        <button type="submit" className="btn btn-danger" disabled={typed !== 'DELETE' || busy}>Delete all my data</button>
      </div>
      {error && <p role="alert" className="form-error">{error}</p>}
    </form>
  )
}
