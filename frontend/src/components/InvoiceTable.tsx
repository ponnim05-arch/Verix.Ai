import type { ReactNode } from 'react'
import { authenticityReportUrl } from '../api'
import { formatWhen } from '../lib/fields'
import type { Entry } from '../lib/records'
import { DownloadLink } from './DownloadLink'
import { Link } from './Link'
import { ReviewText, VerdictChip } from './VerdictChip'

// The checked invoices as rows. `actions` adds the page's own column (deleting, in the history).
export function InvoiceTable({ entries, known, actions, showSender = false }: { entries: Entry[]; known: boolean; actions?: (e: Entry) => ReactNode; showSender?: boolean }) {
  return (
    <div className="invoices-wrap">
      <table className="invoices">
        <thead>
          <tr><th scope="col">Invoice</th><th scope="col">Checked</th><th scope="col">Result</th><th scope="col">Decision</th>{actions && <th scope="col"><span className="visually-hidden">Actions</span></th>}</tr>
        </thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.id}>
              <th scope="row">
                <Link to={{ name: 'doc', id: e.id }} className="invoices-name">{e.filename}</Link>
                <span className="invoices-sub">{[e.result?.number && `No. ${e.result.number}`, e.result?.seller, showSender && e.result?.sent_by].filter(Boolean).join(', ')}</span>
              </th>
              <td className="invoices-when">{formatWhen(e.created_at)}</td>
              <td><Outcome entry={e} known={known} /></td>
              <td>{e.result && <ReviewText status={e.result.review} />}</td>
              {actions && (
                <td className="invoices-actions">
                  {e.result && <DownloadLink format="pdf" url={authenticityReportUrl(e.id)} className="btn btn-quiet">Report</DownloadLink>}
                  {actions(e)}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Outcome({ entry, known }: { entry: Entry; known: boolean }) {
  if (entry.result) return <VerdictChip verdict={entry.result.verdict} />
  if (entry.processing === 'queued' || entry.processing === 'running') return <span className="chip chip-neutral">Checking now</span>
  if (entry.processing === 'failed') return <span className="chip chip-neutral">Could not be read</span>
  return known ? <span className="chip chip-neutral">Not checked for editing</span> : null
}
