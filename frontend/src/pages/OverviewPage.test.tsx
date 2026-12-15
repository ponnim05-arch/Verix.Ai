import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { WorkspaceProvider } from '../workspace'
import type { DocumentResult } from '../types'
import { OverviewPage } from './OverviewPage'

vi.mock('../api')

const summary = (id: string, over = {}) => ({ id, filename: `${id}.png`, created_at: `2026-12-1${id.length}T10:00:00Z`, verified: 4, recovered: 1, needs_review: 2, ...over })
const doc: DocumentResult = {
  id: 'a',
  filename: 'a.png',
  rule_results: [],
  fields: [
    { field: 'total', original_value: null, final_value: null, status: 'needs_review' },
    { field: 'gstin', original_value: 'x', final_value: null, status: 'needs_review', review: { at: 't', decision: 'corrected', value: 'y' } },
  ],
}

function show() {
  return render(<WorkspaceProvider><OverviewPage /></WorkspaceProvider>)
}

describe('OverviewPage', () => {
  it('invites an empty workspace to upload', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, recovered: 0, needs_review: 0 })
    show()
    expect(await screen.findByText('No invoices checked yet.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Check an invoice' })).toHaveAttribute('href', '#/upload')
    expect(screen.getByRole('link', { name: 'Try a sample' })).toBeInTheDocument()
  })

  it('states the totals, counts only unreviewed fields as needing a person and offers the queue', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 4, recovered: 1, needs_review: 2 })
    vi.mocked(api.getDocument).mockResolvedValue(doc)
    show()
    const sentence = await screen.findByText(/documents? checked/)
    expect(sentence).toHaveTextContent('1 document checked, 4 fields verified, 1 recovered, 1 need a person.')
    expect(screen.getByRole('link', { name: 'Review 1 field' })).toHaveAttribute('href', '#/review')
    expect(screen.getByText(/1 field reviewed by you/)).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '4 verified, 1 recovered, 1 needs review, 1 reviewed by you' })).toBeInTheDocument()
  })

  it('shows no review button when nothing waits', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a', { needs_review: 0 })])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 4, recovered: 1, needs_review: 0 })
    show()
    await screen.findByText(/documents? checked/)
    expect(screen.queryByRole('link', { name: /^Review/ })).not.toBeInTheDocument()
  })
})
