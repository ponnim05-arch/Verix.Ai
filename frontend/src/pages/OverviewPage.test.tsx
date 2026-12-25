import { render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { BusinessEntry } from '../apitypes'
import { WorkspaceProvider } from '../workspace'
import { OverviewPage } from './OverviewPage'

vi.mock('../api')

const summary = (id: string, over = {}) => ({ id, filename: `${id}.png`, created_at: `2026-12-1${id.length}T10:00:00Z`, verified: 4, healed: 1, filled: 0, not_recoverable: 2, processing: 'done' as const, ...over })
function show() {
  return render(<WorkspaceProvider><OverviewPage /></WorkspaceProvider>)
}

const entry = (id: string, over: Partial<BusinessEntry> = {}): BusinessEntry => ({
  id, filename: `${id}.png`, created_at: '2026-12-10T10:00:00Z', processing: 'done', section: null, kind: 'invoice', currency: 'INR', number: null, date: null,
  total: null, party: null, net: null, reason: 'Not sorted into sales or purchases', warning: null, duplicate_of: null, ...over,
})
const counted = (id: string, section: 'sale' | 'purchase', party: string) => entry(id, { section, party, net: '20000.00', reason: null })

beforeEach(() => {
  vi.mocked(api.listEntries).mockResolvedValue([])
  vi.mocked(api.getProfile).mockResolvedValue(null)
})

describe('the files, each in one place', () => {
  const files = (name: string) => within(screen.getByRole('region', { name })).queryAllByRole('listitem').map((li) => li.textContent)

  it('has a section for invoices and one for the business, split into sales, purchases and not verified', async () => {
    const list = [entry('u1'), counted('s1', 'sale', 'Lotus Hotel'), counted('p1', 'purchase', 'Salem Rice Mill'),
      entry('x1', { section: 'purchase', reason: 'The invoice date could not be read' })]
    vi.mocked(api.listEntries).mockResolvedValue(list)
    vi.mocked(api.listDocuments).mockResolvedValue(list.map((e) => summary(e.id)))
    vi.mocked(api.getStats).mockResolvedValue({ documents: 4, verified: 16, healed: 4, filled: 0, not_recoverable: 8 })
    show()
    expect(await screen.findByRole('region', { name: 'Sales 1' })).toBeInTheDocument()
    expect(files('Invoices 1')).toEqual([expect.stringContaining('u1.png')])
    expect(files('Sales 1')).toEqual([expect.stringMatching(/s1\.png.*Lotus Hotel, ₹20,000/)])
    expect(files('Purchases 1')).toEqual([expect.stringMatching(/p1\.png.*Salem Rice Mill/)])
    expect(files('Not verified 1')).toEqual([expect.stringMatching(/x1\.png.*The invoice date could not be read/)])
    expect(within(screen.getByRole('region', { name: 'Business 3' })).getAllByRole('listitem')).toHaveLength(3)
    expect(screen.getByRole('link', { name: /^s1\.png/ })).toHaveAttribute('href', '#/doc/s1')
  })

  it('shows the five newest of a long list and links to the rest', async () => {
    const list = Array.from({ length: 7 }, (_, i) => counted(`s${i + 1}`, 'sale', 'Lotus Hotel')) // oldest first, as the API sends them
    vi.mocked(api.listEntries).mockResolvedValue(list)
    vi.mocked(api.listDocuments).mockResolvedValue(list.map((e) => summary(e.id)))
    vi.mocked(api.getStats).mockResolvedValue({ documents: 7, verified: 1, healed: 0, filled: 0, not_recoverable: 0 })
    show()
    expect((await screen.findByRole('link', { name: 'See all 7 sales' }))).toHaveAttribute('href', '#/books/sale')
    expect(files('Sales 7')).toHaveLength(5)
    expect(files('Sales 7')[0]).toContain('s7.png')
    expect(screen.getByText('No purchase bills yet.')).toBeInTheDocument()
  })
})

describe('OverviewPage', () => {
  it('invites an empty workspace to upload', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
    show()
    expect(await screen.findByText('No invoices checked yet.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Check an invoice' })).toHaveAttribute('href', '#/upload')
    expect(screen.getByRole('link', { name: 'Try a sample' })).toBeInTheDocument()
  })

  it('states the totals from the stored counts', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 4, healed: 1, filled: 1, not_recoverable: 2 })
    show()
    const sentence = await screen.findByText(/documents? checked/)
    expect(sentence).toHaveTextContent('1 document checked, 8 fields read.')
    expect(screen.getByRole('img', { name: '4 verified, 1 auto-healed, 1 filled, 2 not recoverable' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Review/ })).not.toBeInTheDocument()
  })

  it('shows the three counts that matter after verified: auto-healed, filled and not recoverable', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 3, verified: 12, healed: 4, filled: 3, not_recoverable: 2 })
    show()
    const figures = await screen.findByRole('group', { name: 'Field totals' })
    const count = (label: string) => within(figures).getByText(label, { selector: 'dt' }).nextElementSibling!.textContent
    expect(count('Verified')).toBe('12')
    expect(count('Auto-healed')).toBe('4')
    expect(count('Filled')).toBe('3')
    expect(count('Not recoverable')).toBe('2')
    expect(screen.queryByText(/needs rev/i)).not.toBeInTheDocument()
  })

  it('has no review link and explains the autonomous steps', async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([summary('a')])
    vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 1, healed: 0, filled: 0, not_recoverable: 0 })
    show()
    await screen.findByText(/document checked/)
    expect(screen.queryByRole('link', { name: /review/i })).not.toBeInTheDocument()
    expect(screen.getByText(/never guesses a value/i)).toBeInTheDocument()
  })
})
