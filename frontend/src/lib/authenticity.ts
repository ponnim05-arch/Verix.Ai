import type { CheckStatus, Finding, Strength, Verdict, VerdictSummary } from '../apitypes'

export const VERDICTS: Record<Verdict, { label: string; tone: string }> = {
  potentially_forged: { label: 'Potentially forged', tone: 'forged' },
  suspicious: { label: 'Suspicious', tone: 'suspicious' },
  unverified: { label: 'Unverified', tone: 'unverified' },
  likely_genuine: { label: 'Likely genuine', tone: 'genuine' },
}
export const VERDICT_ORDER: Verdict[] = ['potentially_forged', 'suspicious', 'unverified', 'likely_genuine']

export const STRENGTHS: Record<Strength, string> = {
  strong: 'Strong evidence', moderate: 'Moderate evidence', weak: 'Weak evidence', info: 'For information',
}

export const CHECKS: Record<CheckStatus, string> = {
  passed: 'Passed', flagged: 'Flagged', not_applicable: 'Does not apply', not_run: 'Not run',
}
const CHECK_ORDER: CheckStatus[] = ['flagged', 'passed', 'not_run', 'not_applicable']

export const sortChecks = <T extends { status: CheckStatus }>(checks: T[]): T[] =>
  [...checks].sort((a, b) => CHECK_ORDER.indexOf(a.status) - CHECK_ORDER.indexOf(b.status))

export const countVerdicts = (rows: VerdictSummary[]): Record<Verdict, number> => {
  const counts: Record<Verdict, number> = { potentially_forged: 0, suspicious: 0, unverified: 0, likely_genuine: 0 }
  for (const row of rows) counts[row.verdict] += 1
  return counts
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
