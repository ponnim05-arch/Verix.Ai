import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from './api'
import App from './App'

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), listSamples: vi.fn(), getDocument: vi.fn(),
}))

beforeEach(() => {
  vi.resetAllMocks()
  window.location.hash = ''
  localStorage.clear()
  vi.mocked(api.listDocuments).mockResolvedValue([])
  vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
  vi.mocked(api.listSamples).mockResolvedValue([])
})

it('offers every module in the navigation and marks the current page', async () => {
  render(<App />)
  const nav = screen.getByRole('navigation', { name: 'Main' })
  const labels = within(nav).getAllByRole('link').map((a) => a.textContent)
  expect(labels).toEqual(['Overview', 'Upload', 'Library', 'Recovery logs', 'Reports', 'Sales and purchases', 'Business report',
    'Profit and departments', 'Products', 'Assistant', 'Business profile', 'Settings'])
  expect(within(nav).getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page')
  await screen.findByText('No invoices checked yet.')
})

it('follows the hash, updates the page title and unknown routes go to the overview', async () => {
  render(<App />)
  await userEvent.click(screen.getByRole('link', { name: 'Settings' }))
  expect(await screen.findByLabelText(/vision provider/i)).toBeInTheDocument()
  expect(document.title).toBe('Settings - VERIX')
  expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute('aria-current', 'page')
  window.location.hash = '#/definitely-not-a-page'
  await waitFor(() => expect(document.title).toBe('Overview - VERIX'))
})

it('keeps the library highlighted while a document is open', async () => {
  vi.mocked(api.getDocument).mockResolvedValue({ id: 'q9', filename: 'q.png', fields: [], rule_results: [] })
  window.location.hash = '#/doc/q9'
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'q.png' })).toBeInTheDocument()
  expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Library' })).toHaveAttribute('aria-current', 'page')
})

it('toggles the dark theme and remembers it', async () => {
  render(<App />)
  const toggle = screen.getByRole('switch', { name: /dark theme/i })
  await userEvent.click(toggle)
  expect(document.documentElement.dataset.theme).toBe('dark')
  expect(toggle).toHaveAttribute('aria-checked', 'true')
  expect(localStorage.getItem('verix.theme')).toBe('dark')
})

it('shows the encryption note in the sidebar', () => {
  render(<App />)
  expect(screen.getByText('Encrypted at rest')).toBeInTheDocument()
})

it('falls back to the overview for #/review and shows no review item or badge', async () => {
  window.location.hash = '#/review'
  render(<App />)
  await waitFor(() => expect(document.title).toBe('Overview - VERIX'))
  expect(await screen.findByText('No invoices checked yet.')).toBeInTheDocument()
  const nav = screen.getByRole('navigation', { name: 'Main' })
  expect(within(nav).queryByRole('link', { name: /review/i })).not.toBeInTheDocument()
  expect(document.body).not.toHaveTextContent(/needs rev|rev\w* queue|reviewe/i)
})

it.each(['#/', '#/upload', '#/library', '#/logs', '#/reports'])('%s offers no way to type or approve a value', async (hash) => {
  vi.mocked(api.listDocuments).mockResolvedValue([{ id: 'a', filename: 'a.png', created_at: '2026-12-15T10:00:00Z', verified: 1, healed: 0, filled: 0, not_recoverable: 1, processing: 'done' }])
  vi.mocked(api.getStats).mockResolvedValue({ documents: 1, verified: 1, healed: 0, filled: 0, not_recoverable: 1 })
  vi.mocked(api.getDocument).mockResolvedValue({ id: 'a', filename: 'a.png', fields: [], rule_results: [] })
  window.location.hash = hash
  render(<App />)
  await waitFor(() => expect(screen.getByRole('main')).not.toHaveTextContent(/^Loading/))
  await new Promise((resolve) => setTimeout(resolve, 20))
  // the only text box outside Settings is the "type DELETE" confirmation on the Reports page
  const textboxes = screen.queryAllByRole('textbox').filter((t) => t.getAttribute('placeholder') !== 'Type DELETE to confirm')
  expect(textboxes).toHaveLength(0)
  expect(screen.queryAllByRole('button', { name: /accept|correct|reject|approve|review/i })).toHaveLength(0)
})
