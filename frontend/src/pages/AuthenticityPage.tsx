import { useEffect, useState } from 'react'
import { listAuthenticity } from '../api'
import type { Verdict, VerdictSummary } from '../apitypes'
import { Link } from '../components/Link'
import { VerdictChip } from '../components/VerdictChip'
import { countVerdicts, VERDICT_ORDER, VERDICTS } from '../lib/authenticity'
import { formatWhen } from '../lib/fields'
import { useWorkspace } from '../workspace-context'

export function AuthenticityPage() {
  const { summaries } = useWorkspace()
  const [rows, setRows] = useState<VerdictSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [only, setOnly] = useState<Verdict | 'all'>('all')

  useEffect(() => {
    let live = true
    listAuthenticity()
      .then((r) => live && setRows(r))
      .catch((e: Error) => live && setError(e.message))
    return () => {
      live = false
    }
  }, [summaries.length])

  const names = new Map(summaries.map((s) => [s.id, s.filename]))
  const checked = [...(rows ?? [])].filter((r) => names.has(r.id)).sort((a, b) => b.analysed_at.localeCompare(a.analysed_at))
  const counts = countVerdicts(checked)
  const shown = only === 'all' ? checked : checked.filter((r) => r.verdict === only)

  return (
    <>
      <header className="page-head page-head-row">
        <div>
          <h1>Authenticity</h1>
          <p className="muted-text">Was this invoice changed after it was made? Each upload is checked on its own original file.</p>
        </div>
        <Link to={{ name: 'upload' }} className="btn btn-primary">Analyse an invoice</Link>
      </header>

      {error && <p role="alert" className="form-error">{error}</p>}
      {rows === null && !error && <p className="muted-text">Loading the history.</p>}
      {rows !== null && checked.length === 0 && (
        <div className="empty">
          <h2>No invoice has been checked yet</h2>
          <p className="muted-text">Upload one PDF, JPG or PNG. Use the original file: a screenshot or a forwarded photo loses most traces.</p>
          <Link to={{ name: 'upload' }} className="btn btn-primary">Analyse an invoice</Link>
        </div>
      )}
      {checked.length > 0 && (
        <>
          <dl className="figures figures-4">
            {VERDICT_ORDER.map((v) => (
              <div key={v} className={`figure figure-verdict-${VERDICTS[v].tone}`}>
                <dt>{VERDICTS[v].label}</dt>
                <dd>{counts[v]}</dd>
              </div>
            ))}
          </dl>
          <div className="toolbar">
            <h2>History</h2>
            <div className="chips" role="group" aria-label="Filter by result">
              <button type="button" className="chip-btn" aria-pressed={only === 'all'} onClick={() => setOnly('all')}>All</button>
              {VERDICT_ORDER.map((v) => (
                <button key={v} type="button" className="chip-btn" aria-pressed={only === v} onClick={() => setOnly(v)}>{VERDICTS[v].label}</button>
              ))}
            </div>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr><th scope="col">Invoice</th><th scope="col">Checked</th><th scope="col">Result</th><th scope="col">Risk points</th></tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.id}>
                    <td className="cell-name"><Link to={{ name: 'doc', id: r.id }} className="doc-link">{names.get(r.id)}</Link></td>
                    <td className="cell-when">{formatWhen(r.analysed_at)}</td>
                    <td className="cell-trust"><VerdictChip verdict={r.verdict} /><span className="counts-text">{r.headline}</span></td>
                    <td>{r.risk_points}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {shown.length === 0 && <p className="empty-row muted-text">No invoice has this result.</p>}
          </div>
          <p className="muted-text auth-foot">“Likely genuine” means no sign of tampering was found. It does not prove who issued the invoice.</p>
        </>
      )}
    </>
  )
}
