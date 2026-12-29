import type { ReviewStatus, Verdict } from '../apitypes'
import { REVIEWS, SHORT, VERDICTS } from '../lib/authenticity'

export function VerdictChip({ verdict }: { verdict: Verdict }) {
  return <span className={`chip verdict-chip verdict-${VERDICTS[verdict].tone}`} title={VERDICTS[verdict].label}>{SHORT[verdict]}</span>
}

// A person's decision is plain text, not a coloured chip: it must never look like the automatic result.
export const ReviewText = ({ status }: { status: ReviewStatus }) => (
  <span className={status === 'none' ? 'review-text muted-text' : 'review-text'}>{REVIEWS[status]}</span>
)
