import type { Confidence, FieldRecord } from '../types'

export const fieldConfidence = (f: Pick<FieldRecord, 'confidence'>): Confidence | null => f.confidence ?? null

export const isLowConfidence = (f: Pick<FieldRecord, 'confidence'>) => fieldConfidence(f)?.level === 'low'

export const ESTIMATE_NOTE =
  'This is an estimate from OCR confidence, rule outcome and agreement between readings. It is not the same as verification status.'

export const LEVEL_WORDS: Record<Confidence['level'], string> = { high: 'High', medium: 'Medium', low: 'Low' }

export const SIGNAL_LABELS: Record<string, string> = {
  ocr: 'OCR confidence',
  rules: 'Rule outcome',
  agreement: 'Agreement between readings',
}
export const signalLabel = (name: string) => SIGNAL_LABELS[name] ?? name
export const signalValue = (value: number | null) => (value === null ? 'no value' : value.toFixed(2))

export const percent = (score: number) => `${Math.round(score * 100)}%`

// The plain-text explanation, also used as the hover title.
export function confidenceTitle(c: Confidence): string {
  const signals = c.signals.map((s) => `${signalLabel(s.name)}: ${signalValue(s.value)} (${s.note})`)
  return [`Estimated confidence ${percent(c.score)}, ${LEVEL_WORDS[c.level].toLowerCase()}.`, ...signals, ESTIMATE_NOTE].join('\n')
}
