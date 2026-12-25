import { useEffect, useState } from 'react'
import { getProfile, listEntries } from '../api'
import type { BusinessEntry, DocumentSummary } from '../apitypes'
import { formatWhen, summaryCounts } from '../lib/fields'
import { GROUPS, groupOf } from '../lib/groups'
import type { Group } from '../lib/groups'
import { formatMoney } from '../lib/money'
import { Link } from './Link'
import { TrustRibbon } from './TrustRibbon'

const SHOWN = 5
const NONE: Record<Group, string> = {
  sale: 'No sales invoices yet.', purchase: 'No purchase bills yet.', unverified: 'Nothing here: every file is in your figures.',
  unsorted: 'No invoices here. The ones you check on the Upload page appear in this list.',
}

// The files of the workspace in two sections: invoices that were only checked, and the business files.
export function FileGroups({ summaries }: { summaries: DocumentSummary[] }) {
  const [data, setData] = useState<{ entries: BusinessEntry[]; currency: string } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    Promise.all([listEntries(), getProfile()])
      .then(([entries, profile]) => { if (live) { setData({ entries: [...entries].reverse(), currency: profile?.currency ?? 'INR' }); setError(null) } }) // newest first
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : 'Could not load your files.'))
    return () => {
      live = false
    }
  }, [summaries]) // an upload or a delete changes them

  if (error) return <p role="alert" className="form-error">{error}</p>
  if (!data) return <p className="muted-text">Loading your files.</p>
  const counts = new Map(summaries.map((s) => [s.id, summaryCounts(s)]))
  const of = (group: Group) => data.entries.filter((e) => groupOf(e) === group)
  const about = (e: BusinessEntry, group: Group) =>
    group === 'unsorted' ? formatWhen(e.created_at) : group === 'unverified' ? e.reason
      : [e.party, e.net !== null && formatMoney(e.net, data.currency)].filter(Boolean).join(', ')

  const files = (group: Group) => {
    const all = of(group)
    if (all.length === 0) return <p className="muted-text">{NONE[group]}</p>
    return (
      <>
        <ul className="recent-list">
          {all.slice(0, SHOWN).map((e) => {
            const ribbon = counts.get(e.id)
            return (
              <li key={e.id}>
                <Link to={{ name: 'doc', id: e.id }} className="recent-link">
                  <span className="recent-name">{e.filename}</span>
                  <span className="recent-when">{about(e, group)}</span>
                  {ribbon && <TrustRibbon size="sm" {...ribbon} />}
                </Link>
              </li>
            )
          })}
        </ul>
        {all.length > SHOWN && <p className="panel-foot"><Link to={{ name: 'books', group }} className="text-link">See all {all.length} {group === 'unsorted' ? 'invoices' : GROUPS[group].toLowerCase()}</Link></p>}
      </>
    )
  }
  const business: Group[] = ['sale', 'purchase', 'unverified']
  const total = business.reduce((n, g) => n + of(g).length, 0)

  return (
    <>
      <section className="panel" aria-labelledby="files-invoices">
        <h2 id="files-invoices">Invoices <span className="group-count">{of('unsorted').length}</span></h2>
        <p className="muted-text">Checked, and not part of your business figures.</p>
        {files('unsorted')}
      </section>
      <section className="panel" aria-labelledby="files-business">
        <h2 id="files-business">Business <span className="group-count">{total}</span></h2>
        <div className="group-columns">
          {business.map((g) => (
            <section key={g} aria-labelledby={`files-${g}`}>
              <h3 id={`files-${g}`}>{GROUPS[g]} <span className="group-count">{of(g).length}</span></h3>
              {files(g)}
            </section>
          ))}
        </div>
      </section>
    </>
  )
}
