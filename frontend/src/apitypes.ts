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

// Profit = sales - purchases + change in unsold stock - expenses, all before tax.
export interface Statement {
  sales: string
  purchases: string
  stock: string
  expenses: string
  profit: string
}

export interface ProductName {
  key: string
  name: string
  keys: string[]
}

export interface ProfitReport {
  year: number
  label: string
  currency: string
  months: (Statement & { month: string; state: 'past' | 'current' | 'future' })[]
  totals: Statement
  years: (Statement & { year: number; label: string })[]
  expense_categories: { category: string; amount: string }[]
  never_sold: { name: string; value: string }[]
  short: string[]
  unclear: string[]
  left_out: number
  same: { a: ProductName; b: ProductName }[]
  joined: { id: string; name: string; names: string[] }[]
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
  facts: string[] // from the records by code, when there is no answer by an AI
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

// The authenticity check (backend app/forensics/model.py).
// potentially_forged is shown as "Edited / manipulation detected"; the name is the stored one.
export type Verdict = 'likely_genuine' | 'suspicious' | 'potentially_forged' | 'ai_generated' | 'unverified'
export type Strength = 'strong' | 'moderate' | 'weak' | 'info'
export type CheckStatus = 'passed' | 'flagged' | 'inconclusive' | 'unavailable' | 'not_applicable' | 'not_run'
export type CheckResult = 'passed' | 'failed' | 'suspicious' | 'inconclusive' | 'not_available'
export type CheckGroup = 'image' | 'pdf' | 'ai' | 'reading' | 'gst' | 'qr' | 'signature' | 'sums' | 'metadata' | 'duplicates'

export interface Check {
  id: string
  label: string
  status: CheckStatus
  summary: string
  group: CheckGroup
  result: CheckResult
  looks_at: string
  limitation: string
}

export interface Finding {
  check: string
  strength: Strength
  title: string
  detail: string
  field: string | null
  page: number | null
  bbox: number[] | null // pixels of the stored page image
  before: string | null
  after: string | null
  reliability: 'high' | 'medium' | 'low' | null
  action: string | null
}

export interface Authenticity {
  version: number
  verdict: Verdict
  headline: string
  reasons: string[]
  risk_points: number // added up by fixed rules, not a probability
  findings: Finding[]
  checks: Check[]
  file: {
    sha256: string
    size: number
    type: 'pdf' | 'jpeg' | 'png' | 'unknown'
    kind: 'digital_pdf' | 'scanned_pdf' | 'image' | 'unknown'
    pages: number
    facts: Record<string, string>
  }
  gstin: {
    number: string | null
    valid_format: boolean | null
    state: string | null
    registry: 'found' | 'not_found' | 'unavailable' | 'not_checked'
    registry_note: string
    legal_name: string | null
    trade_name: string | null
    registration_status: string | null
    registered_address: string | null
  }
  qr: {
    kind: 'none' | 'e_invoice' | 'upi' | 'other' | 'unreadable'
    signature: 'valid' | 'invalid' | 'not_verified' | 'not_applicable'
    note: string
    fields: Record<string, string>
  }
  timeline: { at: string | null; what: string; source: string }[] // the file's own words: dates in it can be set by anyone
  pictures: { name: string; title: string; note: string }[]
  limits: string[]
  analysed_at: string
}

export interface VerdictSummary {
  id: string
  verdict: Verdict
  headline: string
  risk_points: number
  analysed_at: string
  filename: string
  created_at: string
  number: string | null
  seller: string | null
  total: string | null
  currency: string | null
  review: ReviewStatus
  sent_by: string | null // in an organization: who uploaded it
}

// What a person decided about a result (backend app/review.py). It never changes the automatic result.
export type Decision = 'accepted' | 'rejected' | 'ask_seller'
export type ReviewStatus = 'none' | 'waiting' | Decision
export interface Review {
  status: ReviewStatus
  entries: { at: string; by: string; decision: Exclude<ReviewStatus, 'none'>; label: string; note: string; automatic: string }[]
}
export type ReviewView = Review & { may_decide: boolean; labels: Record<string, string> }

export type Role = 'administrator' | 'reviewer' | 'employee'
export interface TeamMember { email: string; role: Role; state: 'invited' | 'active'; since: string; invited_by: string }
export interface Team {
  signed_in: boolean
  email: string | null
  roles: Record<Role, string>
  space: 'organization' | 'personal'
  organization: { name: string; role: Role; state: 'invited' | 'active'; invited_by: string; members: TeamMember[] } | null
}

export interface AuditLine {
  number: number
  at: string
  by: string
  action: string
  label: string
  document: string | null
  filename: string | null
  sha256: string | null
  detail: string
}
export interface AuditTrail { intact: boolean; total: number; lines: AuditLine[] }

// Which optional parts this server has (backend GET /api/status).
export interface ServiceParts { ai_model: boolean; gst_register: boolean; portal_key: boolean; signer_roots: boolean }
