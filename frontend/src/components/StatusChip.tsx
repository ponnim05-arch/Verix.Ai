import type { FieldStatus } from '../types'

const CHIPS: Record<FieldStatus, { label: string; className: string }> = {
  verified: { label: 'Verified', className: 'chip chip-verified' },
  recovered_verified: { label: 'Recovered', className: 'chip chip-recovered' },
  needs_review: { label: 'Needs review', className: 'chip chip-review' },
}

// Only the server's own status can make a chip green. A person's review never does:
// it only changes a needs_review chip to "Reviewed by you" in indigo.
export function StatusChip({ status, reviewed = false }: { status: FieldStatus; reviewed?: boolean }) {
  if (status === 'needs_review' && reviewed) return <span className="chip chip-reviewed">Reviewed by you</span>
  const chip = CHIPS[status]
  return <span className={chip.className}>{chip.label}</span>
}
