import { statusLabel, statusTone } from '../lib/fields'
import type { FieldRecord } from '../types'
import { SourceLinks } from './SourceLinks'

type ChipField = Pick<FieldRecord, 'status'> & Partial<Pick<FieldRecord, 'evidence' | 'reason'>>

// The status of one field, named and coloured by lib/fields. Only the server's own "verified" is green. A healed value
// is teal, a derived one an outlined teal "calculated", one filled from history blue-grey with a link to the earlier
// document, and a field that could not be recovered grey and amber with its reason. `plain` leaves the note out.
export function StatusChip({ field, plain = false }: { field: ChipField; plain?: boolean }) {
  const chip = (
    <span className={`chip chip-${statusTone(field)}`} data-status={field.status}>
      {statusLabel(field)}
    </span>
  )
  if (plain) return chip
  const sources = field.evidence?.source_documents ?? []
  return (
    <span className="status-chip">
      {chip}
      {field.status === 'derived' && <span className="status-note">calculated</span>}
      {field.status === 'from_history' && sources.length > 0 && <span className="status-note"><SourceLinks ids={sources} /></span>}
      {field.status === 'not_recoverable' && field.reason && <span className="status-note">{field.reason}</span>}
    </span>
  )
}
