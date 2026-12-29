import type { CheckGroup, CheckResult, Finding, ReviewStatus, Strength, Verdict } from '../apitypes'

export const VERDICTS: Record<Verdict, { label: string; tone: string }> = {
  potentially_forged: { label: 'Edited / Manipulation Detected', tone: 'forged' },
  ai_generated: { label: 'Potentially AI-Generated or Reconstructed', tone: 'ai' },
  suspicious: { label: 'Suspicious / Requires Investigation', tone: 'suspicious' },
  unverified: { label: 'Unverified / Insufficient Evidence', tone: 'unverified' },
  likely_genuine: { label: 'Likely Genuine', tone: 'genuine' },
}
// For chips and lists, where the full name does not fit.
export const SHORT: Record<Verdict, string> = {
  potentially_forged: 'Edited', ai_generated: 'Possibly AI-made', suspicious: 'Suspicious', unverified: 'Unverified', likely_genuine: 'Likely genuine',
}
export const VERDICT_ORDER: Verdict[] = ['potentially_forged', 'ai_generated', 'suspicious', 'unverified', 'likely_genuine']

export const STRENGTHS: Record<Strength, string> = {
  strong: 'Strong evidence', moderate: 'Moderate evidence', weak: 'Weak evidence', info: 'For information',
}

export const RESULTS: Record<CheckResult, string> = {
  failed: 'Failed', suspicious: 'Suspicious', passed: 'Passed', inconclusive: 'Inconclusive', not_available: 'Not available',
}
export const RESULT_ORDER: CheckResult[] = ['failed', 'suspicious', 'passed', 'inconclusive', 'not_available']

export const sortChecks = <T extends { result: CheckResult }>(checks: T[]): T[] =>
  [...checks].sort((a, b) => RESULT_ORDER.indexOf(a.result) - RESULT_ORDER.indexOf(b.result))

export const CHECK_GROUPS: { id: CheckGroup; title: string }[] = [
  { id: 'image', title: 'Image manipulation' },
  { id: 'pdf', title: 'PDF structure' },
  { id: 'ai', title: 'AI-generated content' },
  { id: 'reading', title: 'Text and fields that were read' },
  { id: 'gst', title: 'GST number' },
  { id: 'qr', title: 'QR code and IRN' },
  { id: 'signature', title: 'Digital signature' },
  { id: 'sums', title: 'Sums, words and dates' },
  { id: 'metadata', title: 'File details' },
  { id: 'duplicates', title: 'Earlier uploads' },
]

export const REVIEWS: Record<ReviewStatus, string> = {
  none: 'Not reviewed', waiting: 'Waiting for review', accepted: 'Accepted', rejected: 'Rejected', ask_seller: 'Original requested',
}

// `stack`: how many earlier marks lie on the same spot, so their numbers can stand side by side.
export interface Mark { number: number; bbox: number[]; strength: Strength; title: string; stack: number }

const touch = (a: number[], b: number[]) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]

// The numbered places on the page; the number is the finding's place in the list, so both can be matched by eye.
export function marksOf(findings: Finding[]): Mark[] {
  const marks: Mark[] = []
  findings.forEach(({ bbox, strength, title }, i) => {
    if (bbox) marks.push({ number: i + 1, bbox, strength, title, stack: marks.filter((m) => touch(m.bbox, bbox)).length })
  })
  return marks
}
