import { ribbonText } from '../lib/fields'
import type { Counts } from '../lib/fields'

type Props = Partial<Counts> & { size?: 'sm' | 'md' | 'lg'; label?: string }

// The trust ribbon: one segment per outcome, sized by count. Green is only the server's "verified"; teal is recovered and
// verified by a rule; amber is waiting (a suggestion or a person); indigo hatching = a person looked, the machine still
// did not verify.
export function TrustRibbon({ verified = 0, recovered = 0, pending = 0, needsReview = 0, reviewed = 0, rejected = 0, notProcessed = 0, size = 'md', label }: Props) {
  const counts = { verified, recovered, pending, needsReview, reviewed, rejected, notProcessed }
  const segments = [
    ['verified', verified],
    ['recovered', recovered],
    ['pending', pending],
    ['needs-review', needsReview],
    ['reviewed', reviewed],
    ['rejected', rejected],
    ['not-processed', notProcessed],
  ] as const
  return (
    <span className={`ribbon ribbon-${size}`} role="img" aria-label={label ?? ribbonText(counts)}>
      {segments.map(([kind, n]) =>
        n > 0 ? <span key={kind} className={`ribbon-seg seg-${kind}`} data-segment={kind} style={{ flexGrow: n }} /> : null,
      )}
    </span>
  )
}
