// The authenticity report in everyday words, for the result page. Nothing is judged here: every line follows from a check's
// own status, and a check that could not run is never shown as a pass.
import type { Authenticity, Verdict } from '../apitypes'
import type { DocumentResult, FieldRecord } from '../types'

export const MEANING: Record<Verdict, { summary: string; caution: string }> = {
  potentially_forged: {
    summary: 'We found direct signs that this invoice was changed.',
    caution: 'Talk to the seller before you decide. This result is not legal proof.',
  },
  ai_generated: {
    summary: 'The file itself says that an AI tool was used to make this picture.',
    caution: 'Do not treat it as the original invoice.',
  },
  suspicious: {
    summary: 'Some details do not fit and need a closer look.',
    caution: 'This result does not prove the invoice is fake.',
  },
  unverified: {
    summary: 'We could not check enough to be sure.',
    caution: 'This does not mean the invoice is fake, and it does not mean it is genuine.',
  },
  likely_genuine: {
    summary: 'We found no signs of editing, and the details agree with each other.',
    caution: 'This does not prove who sent the invoice.',
  },
}

export function nextSteps(report: Authenticity): string[] {
  const photo = report.file.kind !== 'digital_pdf'
  const original = 'Ask the seller for the original PDF and check that one too.'
  const call = 'Call the seller on a number you already know, not the one printed on this invoice.'
  switch (report.verdict) {
    case 'potentially_forged':
      return ['Do not pay yet.', call, 'Ask them to confirm the total and the bank details, and to send the original PDF again.', 'Keep this file and download the report.']
    case 'ai_generated':
      return ['Do not pay on this picture.', call, original, 'Keep this file and download the report.']
    case 'suspicious':
      return ['Wait before you pay.', call, 'Ask about the points listed under Key findings.', ...(photo ? [original] : [])]
    case 'unverified':
      return [...(photo ? [original] : []), 'Confirm the total and the bank details with the seller.', 'Compare the invoice with your order or delivery note.']
    default:
      return ['Check that you ordered and received what is listed.', 'If the bank details are new, confirm them with the seller before you pay.']
  }
}

const SHOWN: [string, string][] = [['vendor_name', 'Seller'], ['invoice_number', 'Invoice number'], ['date', 'Date'], ['tax', 'GST'], ['total', 'Total']]

// read: VERIX confirmed it. unsure: something readable is there, but nothing confirms it. unread / missing: no value to show.
export interface Detail { name: string; state: 'read' | 'unsure' | 'unread' | 'missing'; value: string | null; note?: string }

const CLEAR = 0.55 // the least OCR confidence at which an unconfirmed reading is worth showing
const SHAPE: Record<string, RegExp> = {
  vendor_name: /^(?=(?:.*\p{L}){4})[\p{L}\d .,&()'/-]+$/u,
  invoice_number: /^(?=.*\d)[A-Za-z0-9][A-Za-z0-9/._ -]{2,}$/,
  date: /^\d{1,4}[-/. ][\dA-Za-z]{1,9}[-/., ]+\d{2,4}$/,
  tax: /^(?:₹|Rs\.?|INR|RM|\$|€|£)?\s?\d[\d,]*[.,]\d{2}$/i,
  total: /^(?:₹|Rs\.?|INR|RM|\$|€|£)?\s?\d[\d,]*(?:[.,]\d{2})?$/i,
}

// The five details a person looks for. A value that nothing confirms is shown as such, never as a fact; noise is not shown.
export function detailsOf(fields: FieldRecord[]): Detail[] {
  return SHOWN.map(([field, name]) => {
    const f = fields.find((x) => x.field === field)
    if (f && f.status !== 'not_recoverable' && f.final_value) {
      const note = f.status === 'derived' ? 'Worked out from the other amounts' : f.status === 'from_history' ? 'Taken from your earlier invoices, not read on this one' : undefined
      return { name, state: 'read', value: f.final_value, note }
    }
    const seen = f?.original_value?.trim()
    if (!f || !seen) return { name, state: 'missing', value: null }
    const clear = (f.confidence?.signals ?? []).find((s) => s.name === 'ocr')?.value ?? 0
    if (clear >= CLEAR && SHAPE[field].test(seen)) return { name, state: 'unsure', value: seen, note: 'Not confirmed. Check it on the invoice.' }
    return { name, state: 'unread', value: null }
  })
}

// The further printed details (backend app/details.py): a value only when something on the page proves it.
export const moreDetailsOf = (details: DocumentResult['details']): Detail[] =>
  (details ?? []).map((d) => (d.value !== null
    ? { name: d.label, state: 'read', value: d.value, note: d.note }
    : { name: d.label, state: 'unsure', value: d.original_value, note: d.note }))
