import { useEffect, useState } from 'react'
import { useAccount } from '../account-context'
import { auditCsvUrl, getAudit } from '../api'
import type { AuditTrail } from '../apitypes'
import { DownloadLink } from '../components/DownloadLink'
import { AlertIcon, ShieldIcon } from '../components/Icons'
import { Link } from '../components/Link'
import { formatWhen } from '../lib/fields'

export function AuditPage() {
  const { team } = useAccount()
  const [trail, setTrail] = useState<AuditTrail | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    getAudit().then((t) => live && setTrail(t)).catch((e: Error) => live && setError(e.message))
    return () => { live = false }
  }, [team?.space])
  return (
    <>
      <header className="page-head page-head-row">
        <div><h1>Audit trail</h1><p className="lead">Who did what with which invoice. Lines are only added, never changed.</p></div>
        {trail && trail.total > 0 && <DownloadLink format="csv" url={auditCsvUrl}>Download as CSV</DownloadLink>}
      </header>
      {error && <p role="alert" className="form-error">The audit trail could not be loaded. {error}</p>}
      {!trail && !error && <p className="muted-text" role="status">Loading the audit trail.</p>}
      {trail && trail.total === 0 && <p className="empty-row muted-text">Nothing has been recorded yet. <Link to={{ name: 'upload' }} className="text-link">Check an invoice</Link> to start.</p>}
      {trail && trail.total > 0 && (
        <>
          <p className={trail.intact ? 'trail-state' : 'trail-state trail-broken'} role={trail.intact ? undefined : 'alert'}>
            {trail.intact ? <ShieldIcon size={18} /> : <AlertIcon size={18} />}
            {trail.intact ? 'Every line fits the one before it, so none was changed or taken out.' : 'The lines no longer fit together. Something was changed or removed outside VERIX.'}
          </p>
          <div className="invoices-wrap">
            <table className="invoices audit">
              <thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Who</th><th scope="col">Invoice</th></tr></thead>
              <tbody>
                {trail.lines.map((l) => (
                  <tr key={l.number}>
                    <td className="invoices-when">{formatWhen(l.at)}</td>
                    <th scope="row">{l.label}{l.detail && <span className="invoices-sub">{l.detail}</span>}</th>
                    <td>{l.by}</td>
                    <td>{l.document && l.filename ? <Link to={{ name: 'doc', id: l.document }} className="text-link">{l.filename}</Link> : l.document ? <span className="muted-text">Deleted</span> : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {trail.lines.length < trail.total && <p className="card-note">The newest {trail.lines.length} of {trail.total} lines. The CSV file holds more.</p>}
        </>
      )}
    </>
  )
}
