// The authenticity report in everyday words, for the result page. Nothing is judged here: every line follows from a check's
// own status, and a check that could not run is never shown as a pass. The details page keeps all 18 checks.
import type { Authenticity, Finding, Verdict } from '../apitypes'
import type { FieldRecord } from '../types'

// ok: checked, nothing wrong. alarm / caution: something was found. unknown: it could not be checked, or not well enough
// for a tick (a photo hides most edits, so finding none in one is no all-clear).
export type Mood = 'ok' | 'alarm' | 'caution' | 'unknown'
export interface Row { name: string; mood: Mood; text: string }

export const MEANING: Record<Verdict, { summary: string; caution: string }> = {
  potentially_forged: {
    summary: 'We found direct signs that this invoice was changed.',
    caution: 'Talk to the seller before you decide. This result is not legal proof.',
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

const EDITING = ['pdf_history', 'pdf_overlay', 'pdf_annotations', 'pdf_fonts', 'image_editor', 'image_ink', 'image_paper', 'image_copy', 'image_detector']
// What must have passed before "no signs found" may be said: the same lists as the server's rules (app/forensics/fusion.py).
const EDITING_NEEDED: Record<Authenticity['file']['kind'], string[]> = {
  digital_pdf: ['pdf_history', 'pdf_overlay', 'pdf_annotations', 'pdf_fonts'],
  scanned_pdf: ['image_ink'],
  image: ['image_ink'],
  unknown: [],
}

const againstOf = (report: Authenticity, checks: string[]): Finding[] =>
  report.findings.filter((f) => checks.includes(f.check) && f.strength !== 'info')

function found(name: string, findings: Finding[]): Row {
  const more = findings.length > 1 ? ` (and ${findings.length - 1} more)` : ''
  return { name, mood: findings.some((f) => f.strength === 'strong') ? 'alarm' : 'caution', text: findings[0].title + more }
}

export function rowsOf(report: Authenticity): Row[] {
  const status = (id: string) => report.checks.find((c) => c.id === id)?.status
  const passed = (id: string) => status(id) === 'passed'
  const row = (name: string, checks: string[], otherwise: Omit<Row, 'name'>): Row => {
    const against = againstOf(report, checks)
    return against.length > 0 ? found(name, against) : { name, ...otherwise }
  }
  const unknown = (text: string): Omit<Row, 'name'> => ({ mood: 'unknown', text })
  const ok = (text: string): Omit<Row, 'name'> => ({ mood: 'ok', text })

  const needed = EDITING_NEEDED[report.file.kind]
  const clean = needed.length > 0 && needed.every(passed)
  const photo = report.file.kind !== 'digital_pdf'
  const rows = [
    row('Signs of editing', EDITING, !clean ? unknown('Could not be fully checked')
      : photo ? unknown('None found, but a photo or scan can hide them') : ok('None found')),
    row('Invoice totals', ['arithmetic', 'words', 'pdf_embedded_data'],
      passed('arithmetic') ? ok('The amounts add up')
        : passed('words') ? ok('The total matches the amount in words')
          : passed('pdf_embedded_data') ? ok('The total matches the data inside the PDF')
            : unknown('Could not be checked')),
    row('Invoice date', ['dates'], passed('dates') ? ok('The date is not in the future') : unknown('Could not be read')),
    row('GST number', ['gstin'],
      report.gstin.registry === 'found' ? ok('Found in the register')
        : passed('gstin') ? ok('Correct format. Not looked up in the GST register.') : unknown('None could be checked')),
    row('QR code', ['qr'],
      status('qr') === 'not_applicable' ? unknown('No QR code on this invoice')
        : passed('qr') && report.qr.kind === 'e_invoice' ? ok('Agrees with the page')
          : passed('qr') && report.qr.kind === 'upi' ? ok('Payment code found, nothing contradicts the page')
            : passed('qr') ? unknown('Found, but it says nothing about this invoice') : unknown('Could not be read')),
    row('Seen before', ['duplicate'], passed('duplicate') ? ok('Not in your history') : unknown('Could not be compared')),
  ]
  // shown only when there is something to say: most invoices are not signed, and most files are what they say
  if (status('pdf_signature') === 'flagged' || passed('pdf_signature')) rows.push(row('Digital signature', ['pdf_signature'], ok('Unchanged since it was signed')))
  if (againstOf(report, ['file']).length > 0) rows.push(found('File type', againstOf(report, ['file'])))
  const order: Mood[] = ['alarm', 'caution', 'ok', 'unknown']
  return rows.sort((a, b) => order.indexOf(a.mood) - order.indexOf(b.mood))
}

export function nextSteps(report: Authenticity): string[] {
  const photo = report.file.kind !== 'digital_pdf'
  const original = 'Ask the seller for the original PDF and check that one too.'
  const call = 'Call the seller on a number you already know, not the one printed on this invoice.'
  switch (report.verdict) {
    case 'potentially_forged':
      return ['Do not pay yet.', call, 'Ask them to confirm the total and the bank details, and to send the original PDF again.', 'Keep this file and download the report.']
    case 'suspicious':
      return ['Wait before you pay.', call, 'Ask about the points listed under Key findings.', ...(photo ? [original] : [])]
    case 'unverified':
      return [...(photo ? [original] : []), 'Confirm the total and the bank details with the seller.', 'Compare the invoice with your order or delivery note.']
    default:
      return ['Check that you ordered and received what is listed.', 'If the bank details are new, confirm them with the seller before you pay.']
  }
}

const SHOWN: [string, string][] = [['vendor_name', 'Seller'], ['invoice_number', 'Invoice number'], ['date', 'Date'], ['tax', 'GST'], ['total', 'Total']]

export interface Detail { name: string; value: string | null; note?: string }

// The five details a person looks for. A value VERIX could not read stays empty; one it did not read on this page says so.
export function detailsOf(fields: FieldRecord[]): Detail[] {
  return SHOWN.map(([field, name]) => {
    const f = fields.find((x) => x.field === field)
    if (!f || f.status === 'not_recoverable' || !f.final_value) return { name, value: null }
    const note = f.status === 'derived' ? 'Worked out from the other amounts' : f.status === 'from_history' ? 'Taken from your earlier invoices, not read on this one' : undefined
    return { name, value: f.final_value, note }
  })
}
