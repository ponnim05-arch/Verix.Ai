// Payloads the API returns that are not part of the generated document contract.

export interface DocumentSummary {
  id: string
  filename: string
  created_at: string
  verified: number
  healed: number
  filled: number // derived by calculation or filled from history
  not_recoverable: number
  processing: 'queued' | 'running' | 'done' | 'failed'
}

export interface Stats {
  documents: number
  verified: number
  healed: number
  filled: number
  not_recoverable: number
}

export interface Sample {
  name: string
  title: string
  description: string
}

export type ExportFormat = 'json' | 'csv' | 'pdf'
