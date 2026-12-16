import { statusLabel, statusTone } from '../lib/fields'
import type { FieldRecord } from '../types'

// The status of one field, named and coloured by lib/fields. Only the server's own "verified" is green and "healed"
// (re-read and confirmed) is teal; a derived or history-filled value is amber and says so, never verified.
export function StatusChip({ field }: { field: Pick<FieldRecord, 'status'> }) {
  return (
    <span className={`chip chip-${statusTone(field)}`} data-status={field.status}>
      {statusLabel(field)}
    </span>
  )
}
