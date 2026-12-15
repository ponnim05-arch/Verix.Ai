import { ribbonText } from '../lib/fields'
import type { Counts } from '../lib/fields'

type Props = Partial<Counts> & { size?: 'sm' | 'md' | 'lg'; label?: string }

// The trust ribbon: one segment per outcome, sized by count. Indigo hatching = a person looked, the machine still did not verify.
export function TrustRibbon({ verified = 0, recovered = 0, needsReview = 0, reviewed = 0, size = 'md', label }: Props) {
  const counts = { verified, recovered, needsReview, reviewed }
  const segments = [
    ['verified', verified],
    ['recovered', recovered],
    ['needs-review', needsReview],
    ['reviewed', reviewed],
  ] as const
  return (
    <span className={`ribbon ribbon-${size}`} role="img" aria-label={label ?? ribbonText(counts)}>
      {segments.map(([kind, n]) =>
        n > 0 ? <span key={kind} className={`ribbon-seg seg-${kind}`} data-segment={kind} style={{ flexGrow: n }} /> : null,
      )}
    </span>
  )
}

