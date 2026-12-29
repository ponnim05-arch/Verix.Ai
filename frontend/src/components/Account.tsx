import type { Session } from '../apitypes'
import { plural } from '../lib/fields'
import { GoogleMark } from './Icons'

interface Props { session: Session; reading: number; onSignOut: () => Promise<void>; onCheck: () => Promise<void> }

export function Account({ session, reading, onSignOut, onCheck }: Props) {
  if (session.signed_in) {
    return (
      <>
        <p>Signed in{session.email && <> as <strong>{session.email}</strong></>}. Your invoices are in your account: sign in on another device to see them there.</p>
        <button type="button" className="btn btn-secondary" onClick={() => void onSignOut()}>Sign out</button>
      </>
    )
  }
  if (!session.available || !session.sign_in_url) {
    return (
      <>
        <p>Sign-in is not set up on this server yet. You can use VERIX without it: your invoices stay in this browser, and clearing its cookies ends your access to them.</p>
        <p className="muted-text account-note">To switch it on, whoever runs this server adds a Google sign-in client. The README file of the project explains how, step by step.</p>
      </>
    )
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
