import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { uploadDocument } from './api'
import { saveSettings } from './settings'

beforeEach(() => localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

function stubFetch() {
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ id: 'abc' }) })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

it("sends the user's own provider and key as headers on upload", async () => {
  const fetchMock = stubFetch()
  saveSettings({ provider: 'openrouter', apiKey: 'sk-mine', model: 'x/y' })
  await uploadDocument(new File(['x'], 'a.png'))
  const init = fetchMock.mock.calls[0][1]
  expect(init.headers).toEqual({
    'X-Vision-Provider': 'openrouter',
    'X-Vision-Key': 'sk-mine',
    'X-Vision-Model': 'x/y',
  })
  expect(init.body).toBeInstanceOf(FormData)
})

it('sends no vision headers by default', async () => {
  const fetchMock = stubFetch()
  await uploadDocument(new File(['x'], 'a.png'))
  expect(fetchMock.mock.calls[0][1].headers).toEqual({})
})

it('never puts the key in the URL', async () => {
  const fetchMock = stubFetch()
  saveSettings({ provider: 'nvidia', apiKey: 'nvapi-secret', model: '' })
  await uploadDocument(new File(['x'], 'a.png'))
  expect(String(fetchMock.mock.calls[0][0])).not.toContain('nvapi-secret')
})
