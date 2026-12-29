import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import * as api from './api'
import App from './App'

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  listDocuments: vi.fn(), getStats: vi.fn(), listSamples: vi.fn(), getDocument: vi.fn(), listAuthenticity: vi.fn(), getAuthenticity: vi.fn(),
  getSession: vi.fn(), getTeam: vi.fn(), getReview: vi.fn(),
}))

beforeEach(() => {
  vi.resetAllMocks()
  window.location.hash = ''
  localStorage.clear()
  vi.mocked(api.listDocuments).mockResolvedValue([])
  vi.mocked(api.getStats).mockResolvedValue({ documents: 0, verified: 0, healed: 0, filled: 0, not_recoverable: 0 })
  vi.mocked(api.getSession).mockResolvedValue({ available: false, signed_in: false, email: null, sign_in_url: null })
  vi.mocked(api.getTeam).mockResolvedValue({ signed_in: false, email: null, roles: { administrator: 'Administrator', reviewer: 'Reviewer', employee: 'Employee' }, space: 'personal', organization: null })
  vi.mocked(api.listSamples).mockResolvedValue([])
  vi.mocked(api.listAuthenticity).mockResolvedValue([])
  vi.mocked(api.getAuthenticity).mockRejectedValue(new api.ApiError('This document has no authenticity check.', 404))
})

it('keeps the navigation to four links and marks the current page', async () => {
  render(<App />)
  const nav = screen.getByRole('navigation', { name: 'Main' })
  const labels = within(nav).getAllByRole('link').map((a) => a.textContent)
  expect(labels).toEqual(['Home', 'Check Invoice', 'Dashboard', 'History'])
  expect(within(nav).getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await userEvent.click(screen.getByRole('link', { name: 'Check an Invoice' }))
  expect(await screen.findByLabelText(/choose invoice/i)).toBeInTheDocument()
})

it('keeps every tool one page away, under More tools', async () => {
  render(<App />)
  await userEvent.click(screen.getByRole('link', { name: 'More tools' }))
  await screen.findByRole('heading', { name: 'More tools' })
  const hrefs = within(screen.getByRole('main')).getAllByRole('link').map((a) => a.getAttribute('href'))
  expect(hrefs).toEqual(['#/library', '#/workspace', '#/logs', '#/reports', '#/books', '#/business', '#/profit', '#/assistant', '#/profile', '#/settings'])
})

it('an old link to the authenticity page opens the history', async () => {
  window.location.hash = '#/authenticity'
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'History' })).toBeInTheDocument()
})

it('follows the hash, updates the page title and unknown routes go home', async () => {
  render(<App />)
  await userEvent.click(screen.getByRole('link', { name: 'Settings' }))
  expect(await screen.findByLabelText(/vision provider/i)).toBeInTheDocument()
  expect(document.title).toBe('Settings - VERIX')
  expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute('aria-current', 'page')
  window.location.hash = '#/definitely-not-a-page'
  await waitFor(() => expect(document.title).toBe('Home - VERIX'))
})

it('keeps the history highlighted while a result is open', async () => {
  vi.mocked(api.getDocument).mockResolvedValue({ id: 'q9', filename: 'q.png', fields: [], rule_results: [] })
  window.location.hash = '#/doc/q9'
  render(<App />)
  expect(await screen.findByText('q.png')).toBeInTheDocument()
  expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'History' })).toHaveAttribute('aria-current', 'page')
})

it('toggles the dark theme and remembers it', async () => {
  render(<App />)
  const toggle = screen.getByRole('switch', { name: /dark theme/i })
  await userEvent.click(toggle)
  expect(document.documentElement.dataset.theme).toBe('dark')
  expect(toggle).toHaveAttribute('aria-checked', 'true')
  expect(localStorage.getItem('verix.theme')).toBe('dark')
})

it('says on every page what happens to the file', () => {
  render(<App />)
  expect(screen.getByText(/original file is deleted after the check.*stored encrypted/)).toBeInTheDocument()
})

it('falls back to the home page for #/review and shows no review item or badge', async () => {
  window.location.hash = '#/review'
  render(<App />)
  await waitFor(() => expect(document.title).toBe('Home - VERIX'))
  expect(await screen.findByRole('link', { name: 'Check an Invoice' })).toBeInTheDocument()
  const nav = screen.getByRole('navigation', { name: 'Main' })
  expect(within(nav).queryByRole('link', { name: /review/i })).not.toBeInTheDocument()
  expect(document.body).not.toHaveTextContent(/needs rev|rev\w* queue|reviewe/i)
})

it.each(['#/', '#/upload', '#/history', '#/dashboard', '#/doc/a', '#/doc/a/details', '#/more', '#/workspace', '#/library', '#/logs', '#/reports'])('%s offers no way to type or approve a value', async (hash) => {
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

it('says Sign In only where signing in works', async () => {
  const first = render(<App />)
  expect(await screen.findByRole('link', { name: 'Organization' })).toHaveAttribute('href', '#/team')
  first.unmount()
  vi.mocked(api.getSession).mockResolvedValue({ available: true, signed_in: false, email: null, sign_in_url: 'https://verix.example/api/session/google' })
  render(<App />)
  expect(await screen.findByRole('link', { name: 'Sign In' })).toBeInTheDocument()
})
