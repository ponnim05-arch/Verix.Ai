import type { DocumentSummary } from '../apitypes'

export type Filter = 'all' | 'open' | 'complete'

// "Complete" means every field has a value; "open" means at least one field could not be recovered.
export function matchesFilter(summary: DocumentSummary, filter: Filter): boolean {
  if (filter === 'open') return summary.not_recoverable > 0
  if (filter === 'complete') return summary.processing === 'done' && summary.not_recoverable === 0 && summary.verified + summary.healed + summary.filled > 0
  return true
}

export const newestFirst = (a: DocumentSummary, b: DocumentSummary) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0)

export function filterDocuments(summaries: DocumentSummary[], query: string, filter: Filter, newestFirstOrder: boolean): DocumentSummary[] {
  const needle = query.trim().toLowerCase()
  const shown = summaries.filter((s) => s.filename.toLowerCase().includes(needle) && matchesFilter(s, filter))
  shown.sort(newestFirst)
  return newestFirstOrder ? shown : shown.reverse()
}
