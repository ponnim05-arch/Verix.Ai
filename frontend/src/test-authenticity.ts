import type { Authenticity, CheckStatus, Finding } from './apitypes'

// A report for the tests of the result page: every check of a digital PDF, passed unless the test says otherwise.
const LABELS = ['file', 'pdf_history', 'pdf_overlay', 'pdf_annotations', 'pdf_fonts', 'pdf_signature', 'pdf_embedded_data', 'image_editor',
  'image_ink', 'image_paper', 'image_copy', 'image_detector', 'arithmetic', 'words', 'dates', 'gstin', 'qr', 'duplicate']

export const finding = (changes: Partial<Finding> = {}): Finding => ({
  check: 'pdf_overlay', strength: 'strong', title: 'A printed value was covered', detail: 'It is still in the file.', field: null,
  page: 1, bbox: [100, 200, 300, 240], before: '11,800.00', after: '91,800.00', ...changes,
})

export const report = (statuses: Record<string, CheckStatus> = {}, changes: Partial<Authenticity> = {}): Authenticity => ({
  version: 1, verdict: 'likely_genuine', headline: 'No sign of tampering was found.', reasons: ['No trace of editing was found in the file.'], risk_points: 0,
  findings: [],
  checks: LABELS.map((id) => ({ id, label: id, status: statuses[id] ?? 'passed', summary: '' })),
  file: { sha256: 'ab'.repeat(32), size: 10, type: 'pdf', kind: 'digital_pdf', pages: 1, facts: {} },
  gstin: { number: '27AAPFU0939F1ZV', valid_format: true, state: 'Maharashtra', registry: 'unavailable', registry_note: 'No register is connected.' },
  qr: { kind: 'none', signature: 'not_applicable', note: 'No QR code was found.', fields: {} },
  pictures: [], limits: [], analysed_at: '2026-12-28T06:00:00Z', ...changes,
})
