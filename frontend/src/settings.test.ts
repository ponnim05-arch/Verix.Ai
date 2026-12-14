import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DEFAULT_SETTINGS, loadSettings, saveSettings, visionHeaders } from './settings'

describe('settings storage', () => {
  beforeEach(() => localStorage.clear())

  it('defaults to the server setting', () => {
    expect(loadSettings()).toEqual(DEFAULT_SETTINGS)
    expect(DEFAULT_SETTINGS.provider).toBe('server')
  })

  it('round-trips what was saved', () => {
    const saved = { provider: 'nvidia' as const, apiKey: 'nvapi-x', model: 'meta/some-vlm' }
    expect(saveSettings(saved)).toBe(true)
    expect(loadSettings()).toEqual(saved)
  })

  it('falls back to defaults for corrupt or unexpected stored data', () => {
    localStorage.setItem('verix.vision', '{not json')
    expect(loadSettings()).toEqual(DEFAULT_SETTINGS)
    localStorage.setItem('verix.vision', JSON.stringify({ provider: 'evil', apiKey: 5 }))
    expect(loadSettings()).toEqual(DEFAULT_SETTINGS)
  })

  it('does not crash when browser storage is unavailable', () => {
    const boom = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    expect(loadSettings()).toEqual(DEFAULT_SETTINGS)
    boom.mockRestore()
    const set = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    expect(saveSettings({ provider: 'none', apiKey: '', model: '' })).toBe(false)
    set.mockRestore()
  })
})

describe('visionHeaders', () => {
  it('sends nothing for the server default', () => {
    expect(visionHeaders(DEFAULT_SETTINGS)).toEqual({})
  })

  it('turns vision off explicitly', () => {
    expect(visionHeaders({ provider: 'none', apiKey: 'ignored', model: '' })).toEqual({
      'X-Vision-Provider': 'none',
    })
  })

  it('sends provider, key and only a non-empty model', () => {
    expect(visionHeaders({ provider: 'openrouter', apiKey: ' sk-1 ', model: '' })).toEqual({
      'X-Vision-Provider': 'openrouter',
      'X-Vision-Key': 'sk-1',
    })
    expect(visionHeaders({ provider: 'nvidia', apiKey: 'k', model: 'm/x' })).toMatchObject({
      'X-Vision-Model': 'm/x',
    })
  })

  it('still names the provider when the key is missing, so the server asks for one', () => {
    expect(visionHeaders({ provider: 'nvidia', apiKey: '', model: '' })).toEqual({
      'X-Vision-Provider': 'nvidia',
    })
  })
})
