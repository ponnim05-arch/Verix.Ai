import type { DocumentResult, FieldRecord } from '../types'
import { isReviewed } from './fields'

export interface QueueItem {
  doc: DocumentResult
  field: FieldRecord
}

export function queueItems(docs: DocumentResult[]): { pending: QueueItem[]; reviewed: QueueItem[] } {
  const pending: QueueItem[] = []
  const reviewed: QueueItem[] = []
  for (const doc of docs) {
    for (const field of doc.fields) {
      if (field.status !== 'needs_review') continue
      ;(isReviewed(field) ? reviewed : pending).push({ doc, field })
    }
  }
  return { pending, reviewed }
}
