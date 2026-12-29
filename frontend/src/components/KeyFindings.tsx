import type { Authenticity, Check, CheckResult } from '../apitypes'
import { RESULT_ORDER, RESULTS } from '../lib/authenticity'
import { AlertIcon, CheckIcon, CrossIcon, MinusIcon } from './Icons'

const SYMBOL: Record<CheckResult, React.ReactNode> = {
  failed: <CrossIcon />, suspicious: <AlertIcon size={16} />, passed: <CheckIcon />, inconclusive: <span aria-hidden="true">?</span>, not_available: <MinusIcon />,
}
const MEANS: Record<CheckResult, string> = {
  failed: 'Direct signs of a change.',
  suspicious: 'Something does not fit. This alone is not proof.',
  passed: 'Checked, and nothing wrong was found.',
  inconclusive: 'Checked, but the answer is not clear. This is not a pass.',
  not_available: 'Could not be checked here, or this invoice does not have it.',
}

// Every check of the report under the group its own result puts it in. Nothing is counted as passed because it did not run.
export function KeyFindings({ report }: { report: Authenticity }) {
  return (
    <div className="key-groups">
      {RESULT_ORDER.map((result) => {
        const checks = report.checks.filter((c) => c.result === result)
        if (checks.length === 0) return null
        return <Group key={result} result={result} checks={checks} report={report} />
      })}
    </div>
  )
}

function Group({ result, checks, report }: { result: CheckResult; checks: Check[]; report: Authenticity }) {
  const found = result === 'failed' || result === 'suspicious'
  return (
    <details className={`key-group key-${result}`} open={found || result === 'passed'}>
      <summary>
        <span className="key-icon" aria-hidden="true">{SYMBOL[result]}</span>
        <span className="key-title">{RESULTS[result]}</span>
        <span className="key-count">{checks.length}</span>
      </summary>
      <p className="key-means">{MEANS[result]}</p>
      <ul>
        {checks.map((c) => {
          const titles = found ? [...new Set(report.findings.filter((f) => f.check === c.id && f.strength !== 'info').map((f) => f.title))] : []
          return (
            <li key={c.id}>
              <strong>{c.label}</strong>
              {found ? <p>{titles.length > 0 ? titles.join('. ') : c.summary}</p> : result !== 'passed' && <p>{c.summary}</p>}
            </li>
          )
        })}
      </ul>
    </details>
  )
}
