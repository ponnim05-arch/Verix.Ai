import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { BusinessEntry, RecordsAnswer } from '../apitypes'
import { AssistantPage } from './AssistantPage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  askBusiness: vi.fn(), askGst: vi.fn(), searchInvoices: vi.fn(), getInsights: vi.fn(), getProfile: vi.fn(),
}))

const SOURCE = { source: 'CGST Act, section 22', url: 'https://taxinformation.cbic.gov.in/x', as_of: '2026-12-23', heading: 'Persons liable', text: 'exceeds twenty lakh rupees', close: true }
const ENTRY: BusinessEntry = {
  id: 'a1', filename: 'p1.png', created_at: '', processing: 'done', section: 'purchase', kind: 'invoice', currency: 'INR', number: 'P-1', date: '2026-05-09',
  total: '100.00', party: 'Steel House', net: '100.00', reason: null, warning: null, duplicate_of: null,
}
const ask = async (question: string, button = 'Ask') => {
  await userEvent.type(screen.getByRole('textbox'), question)
  await userEvent.click(screen.getByRole('button', { name: button }))
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getInsights).mockResolvedValue([{ tone: 'down', text: 'Sales in November 2026 were ₹2,750.' }])
  vi.mocked(api.getProfile).mockResolvedValue(null)
})

it('answers about the business and says what the AI receives', async () => {
  vi.mocked(api.askBusiness).mockResolvedValue({ answer: 'Rice fell from 2000.00 to 500.00.', problem: null, needs_key: false, facts: [], entries: [ENTRY] })
  render(<AssistantPage />)
  expect(screen.getByText(/including customer and supplier names, but no page images/)).toBeInTheDocument()
  expect(await screen.findByText('Sales in November 2026 were ₹2,750.')).toBeInTheDocument()
  await ask('Why did sales fall?')
  expect(await screen.findByText('Rice fell from 2000.00 to 500.00.')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Steel House' })).toHaveAttribute('href', '#/doc/a1')
  expect(api.askBusiness).toHaveBeenCalledWith('Why did sales fall?')
})

it('answers from the records without a key, and when the AI fails', async () => {
  vi.mocked(api.askBusiness).mockResolvedValueOnce({ answer: null, problem: null, needs_key: true, facts: ['Profit in 2026-27 is ₹97,500.'], entries: [] })
    .mockResolvedValueOnce({ answer: null, problem: 'the key was rejected', needs_key: false, facts: ['Lotus Hotel: ₹85,000 sold on 5 invoices.'], entries: [] })
    .mockResolvedValueOnce({ answer: null, problem: null, needs_key: true, facts: [], entries: [] })
  render(<AssistantPage />)
  await userEvent.click(screen.getByRole('button', { name: 'Am I making a profit?' })) // an example asks at once
  expect(await screen.findByText('Profit in 2026-27 is ₹97,500.')).toBeInTheDocument()
  expect(screen.getByText(/add an AI key/)).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(await screen.findByText('Lotus Hotel: ₹85,000 sold on 5 invoices.')).toBeInTheDocument()
  expect(screen.getByText('The AI could not write an answer: the key was rejected.')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(await screen.findByText(/could not match this question/)).toBeInTheDocument() // never an empty result
})

it('shows the official passages of a GST answer, and admits when there is none', async () => {
  vi.mocked(api.askGst).mockResolvedValueOnce({ answer: 'The basic limit is 20 lakh [1].', problem: null, needs_key: false, found: true, sources: [SOURCE, { ...SOURCE, source: 'CGST Act, section 23' }] })
    .mockResolvedValueOnce({ answer: null, problem: null, needs_key: true, found: false, sources: [SOURCE] })
  render(<AssistantPage />)
  await userEvent.click(screen.getByRole('button', { name: 'GST rules' }))
  await ask('What is the limit?')
  expect(await screen.findByRole('link', { name: 'CGST Act, section 22' })).toHaveAttribute('href', SOURCE.url)
  expect(screen.getByRole('link', { name: 'CGST Act, section 23', hidden: true }).closest('details')).not.toHaveAttribute('open') // not cited
  expect(screen.getByRole('link', { name: '[1]' })).toHaveAttribute('href', '#passage-1')
  expect(screen.getByText(/not professional tax advice/)).toBeInTheDocument()
  expect(screen.getByText(/often sets a lower fee/)).toBeInTheDocument() // the answer rests on the Act alone
  await ask('How do I cook biryani?')
  expect(await screen.findByText(/it does not guess/)).toBeInTheDocument()
  expect(screen.getByText('The closest passages').closest('details')).not.toHaveAttribute('open')
})

it('finds invoices', async () => {
  vi.mocked(api.searchInvoices).mockResolvedValue({
    entries: [ENTRY],
    by_meaning: true, pending: 3,
  })
  render(<AssistantPage />)
  await userEvent.click(screen.getByRole('button', { name: 'Find invoices' }))
  await ask('office furniture', 'Find')
  expect(await screen.findByRole('link', { name: 'Steel House' })).toHaveAttribute('href', '#/doc/a1')
  expect(screen.getByText(/3 invoices were not looked at yet/)).toBeInTheDocument()
})

it('drops an answer that arrives after the person moved to another topic', async () => {
  let arrive: (a: RecordsAnswer) => void = () => {}
  vi.mocked(api.askBusiness).mockImplementation(() => new Promise((r) => (arrive = r)))
  render(<AssistantPage />)
  await ask('Why did sales fall?')
  await userEvent.click(screen.getByRole('button', { name: 'GST rules' }))
  arrive({ answer: 'Late answer.', problem: null, needs_key: false, facts: [], entries: [] })
  await Promise.resolve()
  expect(screen.queryByText('Late answer.')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
})
