import type { Verdict } from '../apitypes'
import { VERDICTS } from '../lib/authenticity'

export function VerdictChip({ verdict }: { verdict: Verdict }) {
  const { label, tone } = VERDICTS[verdict]
  return <span className={`chip verdict-chip verdict-${tone}`}>{label}</span>
}
