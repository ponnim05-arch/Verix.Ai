// Payloads the API returns that are not part of the generated document contract.

import type { DocumentResult } from './types'

export interface DocumentSummary {
  id: string
  filename: string
  created_at: string
  verified: number
  recovered: number
  needs_review: number
}

export interface Stats {
  documents: number
  verified: number
  recovered: number
  needs_review: number
}

export interface Sample {
  name: string
  title: string
  description: string
}

export type ExportFormat = 'json' | 'csv' | 'pdf'

export type ReviewDecision = 'confirmed' | 'corrected' | 'accepted_suggestion' | 'rejected'

// A person's decision. It never verifies anything. `rejected` carries no value: the server keeps the rejected reading.
export interface ReviewInput {
  decision: ReviewDecision
  value?: string
  note?: string
}

// POST /api/documents/{id}/recover: the updated document, the fields this run verified, and the ones a person must still review.
export interface RecoverResponse {
  result: DocumentResult
  recovered: string[]
  still_needs_review: string[]
}
