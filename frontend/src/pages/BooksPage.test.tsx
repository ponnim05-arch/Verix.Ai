import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { BusinessEntry } from '../apitypes'
import { BatchProvider } from '../batch'
import { BooksPage } from './BooksPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listEntries: vi.fn(), getProfile: vi.fn(), setBusiness: vi.fn(), uploadDocument: vi.fn(), getDocument: vi.fn(), importSpreadsheet: vi.fn(), deleteDocument: vi.fn(),
}))

const entry = (over: Partial<BusinessEntry> = {}): BusinessEntry => ({
  id: 'a1', filename: 's1.png', created_at: '2026-12-01T10:00:00Z', processing: 'done', section: 'sale', kind: 'invoice', currency: 'INR',
  number: 'AT-1', date: '2026-05-09', total: '1180.00', party: 'Lotus Hotel', net: '1000.00', reason: null, warning: null, duplicate_of: null, ...over,
})
const PROFILE = { name: 'Asha Traders', gstin: null, currency: 'INR', year_start_month: 4 }
const show = () => render(<BatchProvider><BooksPage /></BatchProvider>)
const file = (name: string) => new File(['x'], name, { type: 'image/png' })

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.listEntries).mockResolvedValue([entry()])
  vi.mocked(api.getProfile).mockResolvedValue(PROFILE)
  vi.mocked(api.setBusiness).mockResolvedValue()
  vi.mocked(api.getDocument).mockImplementation(async (id) => ({ id, filename: 'x', fields: [], rule_results: [], processing: 'done' }))
})

describe('uploading', () => {
  it('sends several files one after another with their section', async () => {
    let release: (v: api.StartedJob) => void = () => {}
    vi.mocked(api.uploadDocument)
      .mockImplementationOnce(() => new Promise((r) => (release = r)))
      .mockResolvedValue({ id: 'n2', processing: 'queued' })
    show()
    await userEvent.upload(await screen.findByLabelText(/^Purchases/), [file('p1.png'), file('p2.png')])
    expect(api.uploadDocument).toHaveBeenCalledTimes(1) // the second waits for the first
    expect(screen.getByRole('heading', { name: 'Reading 1 of 2' })).toBeInTheDocument()
    release({ id: 'n1', processing: 'queued' })
    expect(await screen.findByRole('heading', { name: '2 files read' })).toBeInTheDocument()
    expect(vi.mocked(api.uploadDocument).mock.calls.map(([f, s]) => [f.name, s])).toEqual([['p1.png', 'purchase'], ['p2.png', 'purchase']])
    await waitFor(() => expect(vi.mocked(api.listEntries).mock.calls.length).toBeGreaterThan(1)) // the list follows
  })

  it('takes dropped files, refuses a wrong type and goes on after a failure', async () => {
    vi.mocked(api.uploadDocument).mockRejectedValueOnce(new api.ApiError('That file could not be opened.', 422)).mockResolvedValue({ id: 'n2', processing: 'queued' })
    show()
    await screen.findByText('Lotus Hotel')
    fireEvent.drop(screen.getByText('Sales', { selector: '.drop-title' }), { dataTransfer: { files: [file('notes.txt'), file('bad.png'), file('good.png')] } })
    expect(await screen.findByRole('heading', { name: '1 file read' })).toBeInTheDocument()
    expect(screen.getByText(/Unsupported file type/)).toBeInTheDocument()
    expect(screen.getByText(/could not be opened/)).toBeInTheDocument()
  })

  it('stops when there is no room left and says so for the rest', async () => {
    vi.mocked(api.uploadDocument).mockRejectedValue(new api.ApiError('This workspace holds the maximum number of documents.', 409))
    show()
    await userEvent.upload(await screen.findByLabelText(/^Sales/), [file('a.png'), file('b.png')])
    expect(await screen.findByText(/there is no room left/)).toBeInTheDocument()
    expect(api.uploadDocument).toHaveBeenCalledTimes(1)
  })
})

describe('the list', () => {
  it('shows each invoice with its amount before tax and links to its document', async () => {
    show()
    const row = (await screen.findByRole('link', { name: 'Lotus Hotel' })).closest('li')!
    expect(screen.getByRole('link', { name: 'Lotus Hotel' })).toHaveAttribute('href', '#/doc/a1')
    expect(row).toHaveTextContent('₹1,000')
    expect(row).toHaveTextContent('s1.png, AT-1, 9 May 2026')
  })

  it('says why an invoice is not counted and what is worth a look, and filters by it', async () => {
    vi.mocked(api.listEntries).mockResolvedValue([
      entry(), entry({ id: 'b', filename: 'x1.png', party: null, net: null, reason: 'The same invoice as s1.png' }),
      entry({ id: 'c', filename: 'w1.png', party: 'Kovai', warning: 'The buyer on this invoice is you. Is it a purchase?' }),
    ])
    show()
    expect(await screen.findByText('Not counted. The same invoice as s1.png.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Worth a look 1' }))
    expect(screen.getByText('The buyer on this invoice is you. Is it a purchase?')).toBeInTheDocument()
    expect(screen.queryByText('Lotus Hotel')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Not sorted 0' })).toBeDisabled()
  })

  it('moves an invoice and loads the list again', async () => {
    show()
    await userEvent.selectOptions(await screen.findByLabelText('Section of s1.png'), 'purchase')
    expect(api.setBusiness).toHaveBeenCalledWith('a1', { section: 'purchase' })
    await userEvent.selectOptions(screen.getByLabelText('Kind of s1.png'), 'credit_note')
    expect(api.setBusiness).toHaveBeenLastCalledWith('a1', { kind: 'credit_note' })
    await waitFor(() => expect(api.listEntries).toHaveBeenCalledTimes(3))
  })

  it('lets a misread currency sign be put right, and cannot sort a document still being read', async () => {
    vi.mocked(api.listEntries).mockResolvedValue([
      entry({ currency: 'EUR', net: null, reason: 'The amounts are in EUR and this report is in INR' }),
      entry({ id: 'b', filename: 'busy.png', processing: 'running', net: null, reason: 'Still being read' }),
    ])
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Count as INR' }))
    expect(api.setBusiness).not.toHaveBeenCalled() // one click must not turn a dollar invoice into rupees
    await userEvent.click(within(screen.getByRole('group', { name: 'The page says EUR. Count its amounts as INR?' })).getByRole('button', { name: 'Yes, count as INR' }))
    expect(api.setBusiness).toHaveBeenCalledWith('a1', { currency: 'INR' })
    expect(screen.getByLabelText('Section of busy.png')).toBeDisabled()
  })

  it('has no way to change a value that was read', async () => {
    show()
    const row = (await screen.findByRole('link', { name: 'Lotus Hotel' })).closest('li')!
    expect(within(row).queryAllByRole('textbox')).toHaveLength(0)
    expect(within(row).queryAllByRole('spinbutton')).toHaveLength(0)
  })

  it('shows a failed change and points to the profile when there is none', async () => {
    vi.mocked(api.getProfile).mockResolvedValue(null)
    vi.mocked(api.setBusiness).mockRejectedValue(new api.ApiError('Storage is unavailable. Try again shortly.', 503))
    show()
    expect(await screen.findByRole('link', { name: 'business profile' })).toHaveAttribute('href', '#/profile')
    await userEvent.selectOptions(screen.getByLabelText('Section of s1.png'), '')
    expect(await screen.findByRole('alert')).toHaveTextContent('Storage is unavailable')
  })
})

describe('deleting', () => {
  const three = [entry({ id: 'a1', filename: 's1.png' }), entry({ id: 'a2', filename: 's2.png', party: 'Meena Stores' }), entry({ id: 'a3', filename: 'p1.png', section: 'purchase', party: 'Salem Rice Mill' })]
  const deleted = () => vi.mocked(api.deleteDocument).mock.calls.map(([id]) => id)
  beforeEach(() => {
    vi.mocked(api.listEntries).mockResolvedValue(three)
    vi.mocked(api.deleteDocument).mockResolvedValue()
  })

  it('asks first, deletes one invoice and shows the list without it', async () => {
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete s1.png' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(api.deleteDocument).not.toHaveBeenCalled()
    vi.mocked(api.listEntries).mockResolvedValue(three.slice(1))
    await userEvent.click(screen.getByRole('button', { name: 'Delete s1.png' }))
    await userEvent.click(within(screen.getByRole('group', { name: /^Delete s1\.png\?/ })).getByRole('button', { name: 'Delete' }))
    expect(deleted()).toEqual(['a1'])
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Lotus Hotel' })).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'All 2' })).toBeInTheDocument()
  })

  it('deletes several at once', async () => {
    show()
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Select s1.png' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select p1.png' }))
    await userEvent.click(screen.getByRole('button', { name: 'Delete 2 selected' }))
    await userEvent.click(within(screen.getByRole('group', { name: /^Delete 2 invoices/ })).getByRole('button', { name: 'Delete' }))
    expect(deleted().sort()).toEqual(['a1', 'a3'])
    await waitFor(() => expect(screen.queryByRole('button', { name: /selected$/ })).not.toBeInTheDocument())
  })

  it('selects only what is shown, and forgets it when another group is opened', async () => {
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Sales 2' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all shown' }))
    expect(screen.getByRole('button', { name: 'Delete 2 selected' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Purchases 1' })) // nobody deletes what they cannot see
    expect(screen.queryByRole('button', { name: /selected$/ })).not.toBeInTheDocument()
  })

  it('says so when one could not be deleted, and shows what is left', async () => {
    vi.mocked(api.deleteDocument).mockRejectedValue(new api.ApiError('Storage is not available.', 503))
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete s1.png' }))
    await userEvent.click(within(screen.getByRole('group', { name: /^Delete s1\.png\?/ })).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('Storage is not available.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Lotus Hotel' })).toBeInTheDocument()
  })
})

describe('the groups', () => {
  const list = [
    entry({ id: 'a1' }), entry({ id: 'a2', section: 'purchase', party: 'Salem Rice Mill', filename: 'p1.png' }),
    entry({ id: 'a3', filename: 'x1.png', party: 'Ravi Canteen', reason: 'The total could not be read', net: null }), entry({ id: 'a4', section: null, party: 'Zetran', reason: 'Not sorted into sales or purchases', net: null }),
  ]

  it('puts every file in one group', async () => {
    vi.mocked(api.listEntries).mockResolvedValue(list)
    show()
    for (const name of ['All 4', 'Sales 1', 'Purchases 1', 'Not verified 1', 'Not sorted 1']) expect(await screen.findByRole('button', { name })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Not verified 1' }))
    expect(screen.getByRole('link', { name: 'Ravi Canteen' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Lotus Hotel' })).not.toBeInTheDocument()
  })

  it('opens at the group the link asks for', async () => {
    vi.mocked(api.listEntries).mockResolvedValue(list)
    render(<BatchProvider><BooksPage group="purchase" /></BatchProvider>)
    expect(await screen.findByRole('button', { name: 'Purchases 1' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('link', { name: 'Lotus Hotel' })).not.toBeInTheDocument()
  })
})

describe('a spreadsheet', () => {
  const sheet = (name: string) => new File(['x'], name, { type: 'text/csv' })

  it('is sent with its section, and the page says what was added and what was not', async () => {
    vi.mocked(api.importSpreadsheet).mockResolvedValue({ added: 2, already: 1, skipped: [{ row: 7, reason: 'The date could not be read' }], skipped_count: 1 })
    show()
    await screen.findByText('Lotus Hotel')
    await userEvent.upload(screen.getByLabelText('Choose a purchases file'), sheet('buys.csv'))
    expect(await screen.findByText('2 invoices added. 1 already here. 1 row not used:')).toBeInTheDocument()
    expect(screen.getByText('Row 7: The date could not be read.')).toBeInTheDocument()
    expect(vi.mocked(api.importSpreadsheet).mock.calls.map(([f, s]) => [f.name, s])).toEqual([['buys.csv', 'purchase']])
    await waitFor(() => expect(vi.mocked(api.listEntries).mock.calls.length).toBeGreaterThan(1))
  })

  it('shows why a file was refused', async () => {
    vi.mocked(api.importSpreadsheet).mockRejectedValue(new api.ApiError('No column with a date was found.', 422))
    show()
    await screen.findByText('Lotus Hotel')
    await userEvent.upload(screen.getByLabelText('Choose a sales file'), sheet('odd.csv'))
    expect(await screen.findByText('No column with a date was found.')).toBeInTheDocument()
  })
})
