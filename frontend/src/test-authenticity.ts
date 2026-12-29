import type { Authenticity, Check, CheckGroup, CheckResult, CheckStatus, Finding, Verdict, VerdictSummary } from './apitypes'

// A report for the tests of the result page: every check of a digital PDF, passed unless the test says otherwise.
const GROUPS: Record<string, CheckGroup> = {
  file: 'metadata', pdf_history: 'pdf', pdf_overlay: 'pdf', pdf_fonts: 'pdf', pdf_signature: 'signature', image_ink: 'image', image_detector: 'image', provenance: 'ai',
  reading: 'reading', arithmetic: 'sums', words: 'sums', gstin: 'gst', gst_register: 'gst', qr: 'qr', duplicate: 'duplicates',
}
const RESULT: Record<CheckStatus, CheckResult> = {
  passed: 'passed', flagged: 'failed', inconclusive: 'inconclusive', unavailable: 'not_available', not_applicable: 'not_available', not_run: 'not_available',
}
const check = (id: string, status: CheckStatus): Check => ({
  id, label: id, status, result: RESULT[status], group: GROUPS[id], summary: `${id} summary`, looks_at: `${id} looks at`, limitation: `${id} cannot`,
})

export const finding = (changes: Partial<Finding> = {}): Finding => ({
  check: 'pdf_overlay', strength: 'strong', title: 'A printed value was covered', detail: 'It is still in the file.', field: null,
  page: 1, bbox: [100, 200, 300, 240], before: '11,800.00', after: '91,800.00', reliability: 'high', action: 'Do not pay yet.', ...changes,
})

export const report = (statuses: Record<string, CheckStatus> = {}, changes: Partial<Authenticity> = {}): Authenticity => ({
  version: 1, verdict: 'likely_genuine', headline: 'No sign of tampering was found.', reasons: ['No trace of editing was found in the file.'], risk_points: 0,
  findings: [],
  checks: Object.keys(GROUPS).map((id) => check(id, statuses[id] ?? 'passed')),
  file: { sha256: 'ab'.repeat(32), size: 10, type: 'pdf', kind: 'digital_pdf', pages: 1, facts: {} },
  gstin: { number: '27AAPFU0939F1ZV', valid_format: true, state: 'Maharashtra', registry: 'unavailable', registry_note: 'No register is connected.', legal_name: null, trade_name: null, registration_status: null, registered_address: null },
  qr: { kind: 'none', signature: 'not_applicable', note: 'No QR code was found.', fields: {} },
  timeline: [], pictures: [], limits: ['It cannot see everything.'], analysed_at: '2026-12-28T06:00:00Z', ...changes,
})

export const row = (id: string, verdict: Verdict, changes: Partial<VerdictSummary> = {}): VerdictSummary => ({
  id, verdict, headline: '', risk_points: 10, analysed_at: '2026-12-28T06:00:00Z', filename: `${id}.pdf`, created_at: '2026-12-28T06:00:00Z',
  number: null, seller: null, total: null, currency: null, review: 'none', sent_by: null, ...changes,
})
