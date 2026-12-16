import type { DocumentSummary, Stats } from '../apitypes'
import { outcomeInfo, summaryCounts } from './fields'
import type { Counts } from './fields'

export interface LibrarySummary {
  outcome: ReturnType<typeof outcomeInfo> | null // null for an empty library
  documents: { total: number; withOpen: number }
  fields: Counts
}

// The library at a glance, from the stored totals the server already gave. A document is "open" when it still has a field
// that could not be recovered.
export function librarySummary(stats: Stats, summaries: DocumentSummary[]): LibrarySummary {
  const documents = { total: stats.documents, withOpen: summaries.filter((s) => s.not_recoverable > 0).length }
  const working = summaries.some((s) => s.processing === 'queued' || s.processing === 'running')
  const outcome =
    stats.documents === 0 ? null : outcomeInfo(working ? 'processing' : stats.not_recoverable > 0 ? 'partial' : 'complete')
  return { outcome, documents, fields: summaryCounts(stats) }
}
