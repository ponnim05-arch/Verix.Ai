import { Fragment, useState } from 'react'
import type { Attempt, FieldRecord } from '../types'
import { StatusChip } from './StatusChip'

const FIELD_LABELS: Record<string, string> = {
  invoice_number: 'Invoice number',
  date: 'Date',
  customer_name: 'Customer',
  subtotal: 'Subtotal',
  tax: 'GST',
  total: 'Total',
  gstin: 'GSTIN',
}

const METHOD_LABELS: Record<Attempt['method'], string> = {
  ocr: 'OCR read',
  enhance_reocr: 'Enhanced re-read',
  alt_ocr: 'Enlarged re-read',
  vision_model: 'Vision model',
}

const confidenceText = (confidence: number | null) =>
  confidence === null ? 'confidence not reported' : `confidence ${confidence.toFixed(2)}`

interface Props {
  fields: FieldRecord[]
  selected?: string | null
  onSelect?: (field: string) => void
}

export function FieldTable({ fields, selected, onSelect }: Props) {
  const [open, setOpen] = useState<Set<string>>(new Set())
  const toggle = (field: string) =>
    setOpen((current) => {
      const next = new Set(current)
      if (!next.delete(field)) next.add(field)
      return next
    })

  return (
    <table className="field-table">
      <thead>
        <tr>
          <th>Field</th>
          <th>Value</th>
          <th>Status</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {fields.map((f) => {
          const history = f.recovery_history ?? []
          const expanded = open.has(f.field)
          return (
            <Fragment key={f.field}>
              <tr className={selected === f.field ? 'selected' : undefined} onClick={() => onSelect?.(f.field)}>
                <td>{FIELD_LABELS[f.field] ?? f.field}</td>
                <td>
                  {f.final_value !== null ? <strong>{f.final_value}</strong> : <span className="value-missing">Not verified</span>}
                  {f.final_value === null && (
                    <div className="original">
                      {f.original_value ? <>Original read: <code>{f.original_value}</code></> : 'Nothing could be read'}
                    </div>
                  )}
                  {f.final_value !== null && f.original_value !== null && f.original_value !== f.final_value && (
                    <div className="original">Original read: <code>{f.original_value}</code></div>
                  )}
                </td>
                <td><StatusChip status={f.status} /></td>
                <td>
                  <button
                    type="button"
                    className="link"
                    aria-expanded={expanded}
                    onClick={(e) => {
                      e.stopPropagation()
                      toggle(f.field)
                    }}
                  >
                    Details
                  </button>
                </td>
              </tr>
              {expanded && (
                <tr className="details">
                  <td colSpan={4}>
                    {f.verification && <p>Verification: {f.verification}</p>}
                    {history.length > 0 ? (
                      <ol>
                        {history.map((a) => (
                          <li key={a.attempt}>
                            {`${a.attempt}. ${METHOD_LABELS[a.method]} → ${a.result ?? 'no reading'} (${confidenceText(a.confidence)})`}
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p>No recovery attempts were needed or possible.</p>
                    )}
                  </td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}
