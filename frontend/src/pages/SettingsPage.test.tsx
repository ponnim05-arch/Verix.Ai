import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { loadSettings, saveSettings } from '../settings'
import { SettingsPage } from './SettingsPage'

beforeEach(() => localStorage.clear())

const pick = (value: string) =>
  fireEvent.change(screen.getByLabelText(/vision provider/i), { target: { value } })

describe('SettingsPage', () => {
  it('explains that the key stays in this browser', () => {
    render(<SettingsPage />)
    expect(screen.getByText(/stays in this browser/i)).toBeInTheDocument()
  })

  it('shows no key field for the server default or for off', () => {
    render(<SettingsPage />)
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument()
    pick('none')
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument()
  })

  it('masks the key and offers the provider default model as a hint', () => {
    render(<SettingsPage />)
    pick('nvidia')
    expect(screen.getByLabelText(/api key/i)).toHaveAttribute('type', 'password')
    expect(screen.getByLabelText(/model/i)).toHaveAttribute('placeholder', 'nvidia/nemotron-3.5-super-vl-120b-a12b')
    pick('openrouter')
    expect(screen.getByLabelText(/model/i)).toHaveAttribute('placeholder', 'qwen/qwen4-35b-a3b')
  })

  it('refuses to save a provider without a key', () => {
    render(<SettingsPage />)
    pick('openrouter')
    fireEvent.click(screen.getByRole('button', { name: /save/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/key is required/i)
    expect(loadSettings().provider).toBe('server')
  })

  it('refuses a key that cannot be sent in a header', () => {
    render(<SettingsPage />)
    pick('openrouter')
    fireEvent.change(screen.getByLabelText(/api key/i), { target: { value: 'kéy ✓' } })
    fireEvent.click(screen.getByRole('button', { name: /save/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/letters, numbers/i)
  })

  it('saves valid settings and confirms', () => {
    render(<SettingsPage />)
    pick('nvidia')
    fireEvent.change(screen.getByLabelText(/api key/i), { target: { value: 'nvapi-abc' } })
    fireEvent.click(screen.getByRole('button', { name: /save/i }))
    expect(screen.getByRole('status')).toHaveTextContent(/saved/i)
    expect(loadSettings()).toEqual({ provider: 'nvidia', apiKey: 'nvapi-abc', model: '' })
  })

  it('loads existing settings and can clear them', () => {
    saveSettings({ provider: 'openrouter', apiKey: 'sk-old', model: 'm/x' })
    render(<SettingsPage />)
    expect(screen.getByLabelText(/vision provider/i)).toHaveValue('openrouter')
    expect(screen.getByLabelText(/api key/i)).toHaveValue('sk-old')
    fireEvent.click(screen.getByRole('button', { name: /clear/i }))
    expect(localStorage.getItem('verix.vision')).toBeNull()
    expect(screen.getByLabelText(/vision provider/i)).toHaveValue('server')
  })
})

describe('switching providers', () => {
  it('never carries a key or model over to a different provider', () => {
    render(<SettingsPage />)
    pick('nvidia')
    fireEvent.change(screen.getByLabelText(/api key/i), { target: { value: 'nvapi-secret' } })
    fireEvent.change(screen.getByLabelText(/model/i), { target: { value: 'nvidia/some-model' } })
    pick('openrouter')
    expect(screen.getByLabelText(/api key/i)).toHaveValue('')
    expect(screen.getByLabelText(/model/i)).toHaveValue('')
    fireEvent.click(screen.getByRole('button', { name: /save/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/key is required/i)
    expect(localStorage.getItem('verix.vision')).toBeNull()
  })
})
