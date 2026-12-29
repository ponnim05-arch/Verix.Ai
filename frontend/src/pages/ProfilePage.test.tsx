import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import { ProfilePage } from './ProfilePage'

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()), getProfile: vi.fn(), saveProfile: vi.fn(),
}))

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/#/profile')
  vi.mocked(api.getProfile).mockResolvedValue(null)
  vi.mocked(api.saveProfile).mockImplementation(async (p) => p)
})

describe('business details', () => {
  it('starts with rupees and an April year, and saves what was entered', async () => {
    render(<ProfilePage />)
    await userEvent.type(await screen.findByLabelText(/Business name/), 'Asha Traders')
    await userEvent.type(screen.getByLabelText(/GSTIN/), '33aapfa0939f1zm')
    expect(screen.getByLabelText(/financial year/)).toHaveDisplayValue('April')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.saveProfile).toHaveBeenCalledWith({ name: 'Asha Traders', gstin: '33AAPFA0939F1ZM', currency: 'INR', year_start_month: 4 }))
  })

  it('asks for a name before sending anything', async () => {
    render(<ProfilePage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the name of your business.')
    expect(api.saveProfile).not.toHaveBeenCalled()
  })

  it("shows the server's reason when a GSTIN is refused and keeps what was typed", async () => {
    vi.mocked(api.getProfile).mockResolvedValue({ name: 'Asha', gstin: '1', currency: 'INR', year_start_month: 1 })
    vi.mocked(api.saveProfile).mockRejectedValue(new api.ApiError('That GSTIN is not valid. Check its 15 characters.', 422))
    render(<ProfilePage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That GSTIN is not valid')
    expect(screen.getByLabelText(/GSTIN/)).toHaveValue('1')
  })
})
