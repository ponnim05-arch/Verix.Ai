// Payloads the API returns that are not part of the generated document contract.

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

export type ExportFormat = 'json' | 'csv'

export interface ReviewInput {
  decision: 'confirmed' | 'corrected'
  value: string
  note?: string
}
