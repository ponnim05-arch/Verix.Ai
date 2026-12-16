import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentResult } from '../types'
import { WorkspaceProvider } from '../workspace'
import { LogsPage } from './LogsPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), getDocument: vi.fn(),
}))

const doc: DocumentResult = {
  id: 'new', filename: 'new.png', rule_results: [],
  events: [
    { at: '2026-12-15T10:00:00Z', kind: 'upload', message: 'Uploaded new.png' },
    { at: '2026-12-15T10:00:02Z', kind: 'recovery', field: 'total', message: 'Re-read total' },
    { at: '2026-12-15T10:00:03Z', kind: 'rule', field: 'total', message: 'Totals do not match' },
    { at: '2026-12-15T10:00:04Z', kind: 'rule', message: 'Totals check failed: expected 25000 but read 26000' },
    { at: '2026-12-15T10:00:04Z', kind: 'rule', message: 'Date check passed: valid' },
    { at: '2026-12-15T10:00:05Z', kind: 'rule', message: 'Verification finished: 0 verified, 0 auto-healed, 0 filled, 7 not recoverable' },
  ],
  fields: [{
    field: 'total', original_value: 'Rs. 2,5O0', final_value: null, status: 'not_recoverable',
    recovery_history: [{ attempt: 1, method: 'enhance_reocr', result: 'Rs. 2,500', confidence: 0.5 }],
  }],
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.listDocuments).mockResolvedValue([
    { id: 'old', filename: 'old.png', created_at: '2026-12-10T10:00:00Z', verified: 1, healed: 0, filled: 0, not_recoverable: 0, processing: 'done' },
    { id: 'new', filename: 'new.png', created_at: '2026-12-15T10:00:00Z', verified: 0, healed: 0, filled: 0, not_recoverable: 1, processing: 'done' },
  ])
  vi.mocked(api.getStats).mockResolvedValue({ documents: 2, verified: 1, healed: 0, filled: 0, not_recoverable: 1 })
  vi.mocked(api.getDocument).mockImplementation(async (id) => (id === 'new' ? doc : { ...doc, id: 'old', filename: 'old.png', events: [], fields: [] }))
})

describe('LogsPage', () => {
  const show = () => render(<WorkspaceProvider><LogsPage /></WorkspaceProvider>)

  it('opens the newest document, with its timeline and before and after', async () => {
    show()
    expect(await screen.findByText('Uploaded new.png')).toBeInTheDocument()
    expect(api.getDocument).toHaveBeenCalledWith('new')
    expect(screen.getByLabelText('Document')).toHaveValue('new')
    const trail = screen.getByRole('list', { name: 'Recovery trail' })
    expect(within(trail).getByText('Original reading')).toBeInTheDocument()
    expect(within(trail).getByText(/Enhanced re-read/)).toBeInTheDocument()
  })

  it('shows each field\'s recovery events as a timeline with outcomes, and keeps the trail for a field with none', async () => {
    const event = {
      id: 'r0-total-1', run: 0, at: '2026-12-15T10:00:02Z', field: 'total', attempt: 1, original_value: null,
      detected_error: 'No legible text was read for the total', error_category: 'unreadable_region' as const, diagnosis: 'The region may be blurred.',
      method: 'enhance_reocr' as const, recovered_value: null, confidence_before: null, confidence_after: null,
      validation_result: 'not_checked' as const, outcome: 'skipped' as const,
    }
    vi.mocked(api.getDocument).mockImplementation(async () => ({
      ...doc,
      recovery_runs: 1,
      recovery_events: [event, { ...event, id: 'r1-total-1', run: 1, outcome: 'unsuccessful' as const }],
      fields: [
        doc.fields[0],
        { field: 'gstin', original_value: 'x', final_value: null, status: 'not_recoverable' as const, recovery_history: [{ attempt: 1, method: 'ocr' as const, result: 'x', confidence: 0.5 }] },
      ],
    }))
    show()
    const panel = (await screen.findByRole('heading', { name: 'Recovery attempts' })).closest('section')!
    expect(within(panel).getByText('Initial processing')).toBeInTheDocument()
    expect(within(panel).getByText('Retry 1')).toBeInTheDocument()
    expect(within(panel).getByText('Skipped')).toBeInTheDocument()
    expect(within(panel).getByText('Attempted but unsuccessful')).toBeInTheDocument()
    expect(within(panel).getByRole('list', { name: 'Recovery trail' })).toBeInTheDocument()
  })

  it('marks failed rule events as failed and never as passed', async () => {
    show()
    const failed = (await screen.findByText(/Totals check failed/)).closest('li')
    expect(failed).toHaveClass('tl-rule-failed')
    expect(failed).not.toHaveClass('tl-rule-passed')
    expect(screen.getByText(/Date check passed/).closest('li')).toHaveClass('tl-rule-passed')
    const finished = screen.getByText(/Verification finished/).closest('li')
    expect(finished).not.toHaveClass('tl-rule-passed')
    expect(finished).not.toHaveClass('tl-rule-failed')
  })

  it('filters the timeline by kind', async () => {
    show()
    await screen.findByText('Uploaded new.png')
    await userEvent.click(screen.getByRole('button', { name: 'Rule check' }))
    expect(screen.getByText('Totals do not match')).toBeInTheDocument()
    expect(screen.queryByText('Uploaded new.png')).not.toBeInTheDocument()
  })

  it('says so when a document has no events', async () => {
    show()
    await screen.findByText('Uploaded new.png')
    await userEvent.selectOptions(screen.getByLabelText('Document'), 'old')
    expect(await screen.findByText(/No events were recorded/)).toBeInTheDocument()
  })

  it('has an empty state', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
    show()
    expect(await screen.findByText('No logs yet')).toBeInTheDocument()
  })
})
