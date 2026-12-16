import { ribbonText } from '../lib/fields'
import type { Counts } from '../lib/fields'

type Props = Partial<Counts> & { size?: 'sm' | 'md' | 'lg'; label?: string }

// The trust ribbon: one segment per status, sized by count. Green is only the server's "verified"; teal is auto-healed
// (re-read and confirmed); blue-grey hatching is a calculated or history-filled value, which is shown but not verified;
// amber is a field that could not be recovered.
export function TrustRibbon({ verified = 0, healed = 0, filled = 0, notRecoverable = 0, size = 'md', label }: Props) {
  const counts = { verified, healed, filled, notRecoverable }
  const segments = [
    ['verified', verified],
    ['healed', healed],
    ['filled', filled],
    ['unrecovered', notRecoverable],
  ] as const
  return (
    <span className={`ribbon ribbon-${size}`} role="img" aria-label={label ?? ribbonText(counts)}>
      {segments.map(([kind, n]) =>
        n > 0 ? <span key={kind} className={`ribbon-seg seg-${kind}`} data-segment={kind} style={{ flexGrow: n }} /> : null,
      )}
    </span>
  )
}
