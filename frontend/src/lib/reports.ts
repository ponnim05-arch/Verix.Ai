import type { DocumentSummary, Stats } from '../apitypes'
import type { DocumentResult } from '../types'
import { countFields, outcomeInfo } from './fields'
import type { Counts } from './fields'

export interface LibrarySummary {
  outcome: ReturnType<typeof outcomeInfo> | null // null for an empty library
  documents: { total: number; withOpen: number }
  // The split of the fields a person still has to look at. null when it cannot be stated truthfully (see below).
  fields: Counts | null
}

// The library at a glance, from numbers the server already gave: the stored totals and the documents that hold open
// fields. A figure that cannot be known here is left out, not estimated: the open-field split needs every such document,
// so it is withheld when the queue was capped or a document failed to load (its fields would not add up to the total).
export function librarySummary(stats: Stats, summaries: DocumentSummary[], openDocs: DocumentResult[], capped: boolean): LibrarySummary {
  const documents = { total: stats.documents, withOpen: summaries.filter((s) => s.needs_review > 0).length }
  const outcome = stats.documents === 0 ? null : outcomeInfo(stats.needs_review > 0 ? 'needs_review' : stats.recovered > 0 ? 'recovered' : 'verified')
  const open = countFields(openDocs.flatMap((d) => d.fields.filter((f) => f.status === 'needs_review')))
  const openTotal = open.pending + open.needsReview + open.reviewed + open.rejected + open.notProcessed
  const known = !capped && openTotal === stats.needs_review
  return { outcome, documents, fields: known ? { ...open, verified: stats.verified, recovered: stats.recovered } : null }
}
