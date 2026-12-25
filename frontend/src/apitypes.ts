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

export type ProductUse = 'stock' | 'service' | 'own_use'

export interface ProductRow {
  id: string | null
  key: string
  name: string
  department: string | null
  use: ProductUse
  names: { key: string; name: string }[]
  sold: string
  bought: string
  suggestion: { key: string; name: string } | null
}

export interface GroupRow {
  name: string
  sales: string
  months: string[]
  cost: string | null
  profit: string | null
  profit_on: string
  change: { previous_month: string | null; last_year: string | null }
}

export interface ProfitReport {
  year: number
  label: string
  currency: string
  months: string[]
  latest_month: string | null
  sales: string
  known_sales: string
  cost: string | null
  gross_profit: string | null
  expenses: string
  expense_categories: { category: string; amount: string }[]
  net_profit: string | null
  departments: GroupRow[]
  products: (GroupRow & { key: string; department: string | null })[]
  unknown: { name: string; reason: string; sales: string }[]
}

export interface Expense {
  id: string
  date: string
  category: string
  amount: string
  note: string
}

export interface Insight {
  tone: 'up' | 'down' | 'note'
  text: string
}

export interface ImportResult {
  added: number
  already: number
  skipped: { row: number; reason: string }[]
  skipped_count: number
}

export interface BusinessAnswer {
  answer: string | null
  problem: string | null
  needs_key: boolean
}

export interface RecordsAnswer extends BusinessAnswer {
  entries: BusinessEntry[] // the invoices the answer names
}

export interface GstAnswer extends BusinessAnswer {
  found: boolean
  sources: { source: string; url: string; as_of: string; heading: string; text: string; close: boolean }[]
}

export interface SearchResult {
  entries: BusinessEntry[]
  by_meaning: boolean
  pending: number
}
