import type { DocumentSummary } from '../apitypes'
import type { Counts } from './fields'

export type Filter = 'all' | 'review' | 'verified'

// "Fully verified" means the machine verified every field: a field a person reviewed does not count.
export function matchesFilter(counts: Counts, summary: DocumentSummary, filter: Filter): boolean {
  if (filter === 'review') return counts.needsReview > 0
  if (filter === 'verified') return summary.needs_review === 0 && summary.verified + summary.recovered > 0
  return true
}

export const newestFirst = (a: DocumentSummary, b: DocumentSummary) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0)

export function filterDocuments(
  summaries: DocumentSummary[],
  countsOf: (s: DocumentSummary) => Counts,
  query: string,
  filter: Filter,
  newestFirstOrder: boolean,
): DocumentSummary[] {
  const needle = query.trim().toLowerCase()
  const shown = summaries.filter((s) => s.filename.toLowerCase().includes(needle) && matchesFilter(countsOf(s), s, filter))
  shown.sort(newestFirst)
  return newestFirstOrder ? shown : shown.reverse()
}
