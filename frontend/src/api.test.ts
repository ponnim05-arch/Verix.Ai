import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  deleteAll,
  deleteDocument,
  exportUrl,
  fetchExport,
  getStats,
  listDocuments,
  listSamples,
  recoverDocument,
  removeReview,
  reviewField,
  runSample,
  uploadDocument,
} from './api'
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

describe('library, review and export calls', () => {
  const ok = (body: unknown, status = 200) => ({ ok: true, status, json: async () => body })

  it('lists documents and reads stats from the same origin', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(ok([{ id: 'a' }])).mockResolvedValueOnce(ok({ documents: 1 }))
    vi.stubGlobal('fetch', fetchMock)
    expect(await listDocuments()).toEqual([{ id: 'a' }])
    expect(await getStats()).toEqual({ documents: 1 })
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual(['/api/documents', '/api/stats'])
  })

  it('lists samples and runs one with the same vision headers as an upload', async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ id: 'abc' }, 201))
    vi.stubGlobal('fetch', fetchMock)
    saveSettings({ provider: 'openrouter', apiKey: 'sk-mine', model: '' })
    await listSamples()
    await runSample('blurred_total')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/samples')
    const [url, init] = fetchMock.mock.calls[1]
    expect(url).toBe('/api/samples/blurred_total')
    expect(init.method).toBe('POST')
    expect(init.headers).toEqual({ 'X-Vision-Provider': 'openrouter', 'X-Vision-Key': 'sk-mine' })
    expect(String(url)).not.toContain('sk-mine')
  })

  it('sends a review as JSON with PUT and removes it with DELETE', async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ id: 'd1' }))
    vi.stubGlobal('fetch', fetchMock)
    await reviewField('d1', 'total', { decision: 'corrected', value: '25,000.00', note: 'blurred' })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/documents/d1/fields/total/review')
    expect(init.method).toBe('PUT')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(init.body)).toEqual({ decision: 'corrected', value: '25,000.00', note: 'blurred' })
    await removeReview('d1', 'total')
    expect(fetchMock.mock.calls[1][0]).toBe('/api/documents/d1/fields/total/review')
    expect(fetchMock.mock.calls[1][1].method).toBe('DELETE')
  })

  it('deletes one document or all of them and accepts an empty 204', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce({ ok: true, status: 204 }).mockResolvedValueOnce(ok({ deleted: 3 }))
    vi.stubGlobal('fetch', fetchMock)
    await deleteDocument('d1')
    expect(await deleteAll()).toEqual({ deleted: 3 })
    expect(fetchMock.mock.calls[0]).toEqual(['/api/documents/d1', { method: 'DELETE' }])
    expect(fetchMock.mock.calls[1]).toEqual(['/api/documents', { method: 'DELETE' }])
  })

  it('builds export links for one document and for the library', () => {
    expect(exportUrl('csv')).toBe('/api/export?format=csv')
    expect(exportUrl('pdf')).toBe('/api/export?format=pdf')
    expect(exportUrl('pdf', 'd1')).toBe('/api/documents/d1/export?format=pdf')
    expect(exportUrl('json', 'd1')).toBe('/api/documents/d1/export?format=json')
  })

  it('shows the server error verbatim and keeps the status', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({ ok: false, status: 429, json: async () => ({ detail: 'Too many uploads. Wait a few minutes and try again.' }) }),
    )
    const error = await runSample('clean').catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.message).toBe('Too many uploads. Wait a few minutes and try again.')
    expect(error.status).toBe(429)
  })

  it('explains a network failure without exposing internals', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(getStats()).rejects.toThrow(/could not reach the server/i)
  })
})

describe('first visit', () => {
  it('fires the first request alone, so the browser is given exactly one workspace cookie', async () => {
    vi.resetModules()
    const api = await import('./api')
    let release: () => void = () => {}
    const gate = new Promise<void>((resolve) => { release = resolve })
    const fetchMock = vi.fn().mockImplementation(async () => {
      if (fetchMock.mock.calls.length === 1) await gate // the cookie-minting response is still in flight
      return { ok: true, json: async () => [] }
    })
    vi.stubGlobal('fetch', fetchMock)
    const all = Promise.all([api.listDocuments(), api.getStats(), api.listSamples()])
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(fetchMock).toHaveBeenCalledTimes(1)
    release()
    await all
    expect(fetchMock).toHaveBeenCalledTimes(3)
    await api.listDocuments() // later calls do not wait
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })

  it('does not hold the others back for ever when the first request fails', async () => {
    vi.resetModules()
    const api = await import('./api')
    const fetchMock = vi.fn().mockRejectedValueOnce(new TypeError('offline')).mockResolvedValue({ ok: true, json: async () => [] })
    vi.stubGlobal('fetch', fetchMock)
    const [first, second] = await Promise.allSettled([api.listDocuments(), api.listSamples()])
    expect(first.status).toBe('rejected')
    expect(second.status).toBe('fulfilled')
  })
})

describe('intelligent recovery', () => {
  const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body })

  it('posts to the recover endpoint with the same vision headers as an upload, never in the URL', async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ result: { id: 'd1' }, recovered: ['total'], still_needs_review: [] }))
    vi.stubGlobal('fetch', fetchMock)
    saveSettings({ provider: 'openrouter', apiKey: 'sk-mine', model: 'x/y' })
    const out = await recoverDocument('d1', ['total'])
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/documents/d1/recover')
    expect(String(url)).not.toContain('sk-mine')
    expect(init.method).toBe('POST')
    expect(init.headers).toEqual({
      'Content-Type': 'application/json',
      'X-Vision-Provider': 'openrouter',
      'X-Vision-Key': 'sk-mine',
      'X-Vision-Model': 'x/y',
    })
    expect(JSON.parse(init.body)).toEqual({ fields: ['total'] })
    expect(out.recovered).toEqual(['total'])
  })

  it('retries every field that needs review when no fields are named, with explicit settings', async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ result: { id: 'd1' }, recovered: [], still_needs_review: ['total'] }))
    vi.stubGlobal('fetch', fetchMock)
    await recoverDocument('d1', undefined, { provider: 'none', apiKey: '', model: '' })
    const [, init] = fetchMock.mock.calls[0]
    expect(init.headers).toEqual({ 'Content-Type': 'application/json', 'X-Vision-Provider': 'none' })
    expect(JSON.parse(init.body)).toEqual({})
  })

  it('surfaces the fixed server messages as ApiError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({ ok: false, status: 409, json: async () => ({ detail: 'A recovery is already running for this document.' }) }),
    )
    const error = await recoverDocument('d1').catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(409)
  })
})

describe('fetchExport', () => {
  const file = (disposition: string | null, ok = true, status = 200) => ({
    ok,
    status,
    headers: { get: (name: string) => (name.toLowerCase() === 'content-disposition' ? disposition : null) },
    blob: async () => new Blob(['%PDF-']),
    json: async () => ({ detail: 'Storage is unavailable. Try again in a moment.' }),
  })

  it('returns the file and the name the server chose', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(file('attachment; filename="verix-report-abc.pdf"')))
    const out = await fetchExport('pdf', 'abc')
    expect(out.filename).toBe('verix-report-abc.pdf')
    expect(await out.blob.text()).toBe('%PDF-')
    expect(vi.mocked(fetch).mock.calls[0][0]).toBe('/api/documents/abc/export?format=pdf')
  })

  it('falls back to a plain name when the header is missing or unsafe', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(file(null)))
    expect((await fetchExport('csv')).filename).toBe('verix-report.csv')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(file('attachment; filename="../../x.pdf"')))
    expect((await fetchExport('pdf')).filename).toBe('verix-report.pdf')
  })

  it('throws the server message on a failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(file(null, false, 503)))
    const error = await fetchExport('pdf').catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.message).toBe('Storage is unavailable. Try again in a moment.')
  })
})
