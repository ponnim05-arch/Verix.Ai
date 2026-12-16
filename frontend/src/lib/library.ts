import type { DocumentSummary } from '../apitypes'

export type Filter = 'all' | 'complete' | 'healed' | 'filled' | 'not_recoverable' | 'processing'

// "Complete" means every field has a value; the others pick documents that have at least one field of that status.
export function matchesFilter(summary: DocumentSummary, filter: Filter): boolean {
  if (filter === 'healed') return summary.healed > 0
  if (filter === 'filled') return summary.filled > 0
  if (filter === 'not_recoverable') return summary.not_recoverable > 0
  if (filter === 'processing') return summary.processing === 'queued' || summary.processing === 'running'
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
