import { fieldState, stateLabel, stateTone } from '../lib/fields'
import type { FieldRecord } from '../types'

type Props = { field: Pick<FieldRecord, 'status'> & Partial<Pick<FieldRecord, 'state' | 'review' | 'suggestion'>> }

// The verification state of one field, named and coloured by lib/fields. Only the server's own status can make a chip
// green (verified) or teal (recovered and verified by a rule). A person's review is indigo and says so; a suggestion
// that no rule has confirmed is amber.
export function StatusChip({ field }: Props) {
  return (
    <span className={`chip chip-${stateTone(field)}`} data-state={fieldState(field)}>
      {stateLabel(field)}
    </span>
  )
}
