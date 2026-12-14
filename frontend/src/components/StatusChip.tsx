import type { FieldStatus } from '../types'

const CHIPS: Record<FieldStatus, { label: string; className: string }> = {
  verified: { label: 'Verified', className: 'chip chip-green' },
  recovered_verified: { label: 'Recovered', className: 'chip chip-green' },
  needs_review: { label: 'Needs review', className: 'chip chip-amber' },
}

export function StatusChip({ status }: { status: FieldStatus }) {
  const chip = CHIPS[status]
  return <span className={chip.className}>{chip.label}</span>
}
