import { useEffect, useRef, useState } from 'react'

interface Props {
  label: string // the button that starts the action
  question: string // asked before it happens
  confirmLabel: string
  onConfirm: () => Promise<void> | void
  className?: string
  ariaLabel?: string
}

// Two steps for anything destructive: the first press only asks.
export function ConfirmAction({ label, question, confirmLabel, onConfirm, className = 'btn btn-danger-quiet', ariaLabel }: Props) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ask = useRef<HTMLButtonElement>(null)
  const yes = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (asking) yes.current?.focus()
  }, [asking])

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      await onConfirm()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That did not work.')
    } finally {
      setBusy(false)
      setAsking(false)
    }
  }

  if (!asking) {
    return (
      <>
        <button ref={ask} type="button" className={className} aria-label={ariaLabel} onClick={() => setAsking(true)}>{label}</button>
        {error && <span role="alert" className="form-error inline-error">{error}</span>}
      </>
    )
  }
  return (
    <span className="confirm" role="group" aria-label={question} onKeyDown={(e) => { if (e.key === 'Escape') { setAsking(false); ask.current?.focus() } }}>
      <span className="confirm-q">{question}</span>
      <button ref={yes} type="button" className="btn btn-danger" disabled={busy} onClick={() => void confirm()}>{confirmLabel}</button>
      <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => setAsking(false)}>Cancel</button>
    </span>
  )
}
