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

// The business part (app/business.py). Amounts are decimal text, so nothing is rounded on the way.
export type Section = 'sale' | 'purchase'
export type DocumentKind = 'invoice' | 'credit_note' | 'debit_note' | 'proforma'

export interface Session {
  available: boolean
  signed_in: boolean
  email: string | null
  sign_in_url: string | null
}

export interface Profile {
  name: string
  gstin: string | null
  currency: string
  year_start_month: number
}

export interface BusinessEntry {
  id: string
  filename: string
  created_at: string
  processing: 'queued' | 'running' | 'done' | 'failed'
  section: Section | null
  kind: DocumentKind
  currency: string | null
  number: string | null
  date: string | null
  total: string | null
  party: string | null
  net: string | null // before tax, signed; null when it is not counted
  reason: string | null // why it is not counted
  warning: string | null
  duplicate_of: string | null
}

export interface Figures {
  net: string
  tax: string
  total: string
  count: number
  ids: string[]
}

export type MonthFigures = Figures & { change: { previous_month: string | null; last_year: string | null } }

export interface ReportMonth {
  month: string // 2026-04
  state: 'past' | 'current' | 'future'
  sales: MonthFigures
  purchases: MonthFigures
  difference: string
}

export interface YearSummary {
  label: string
  sales: Figures
  purchases: Figures
  difference: string
  tax_difference: string
}

export interface BusinessReport {
  business: string | null
  currency: string
  year: number
  label: string
  years: number[]
  months: ReportMonth[]
  totals: YearSummary
  previous_year: YearSummary
  left_out: { id: string; filename: string; section: Section | null; reason: string }[]
  warnings: { id: string; filename: string; section: Section; warning: string }[]
}
