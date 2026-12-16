import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../api'
import type { DocumentResult } from '../types'
import { useJob } from './useJob'

vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../api')>()), getDocument: vi.fn() }))

const doc = (processing: DocumentResult['processing'], over: Partial<DocumentResult> = {}): DocumentResult => ({
  id: 'j1', filename: 'a.png', fields: [], rule_results: [], processing, ...over,
})
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

beforeEach(() => {
  vi.resetAllMocks()
  vi.useFakeTimers()
})
afterEach(() => vi.useRealTimers())

describe('useJob', () => {
  it('reads once and stops for a document that is already done', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc('done'))
    const { result } = renderHook(() => useJob('j1'))
    await tick(10)
    expect(result.current.doc?.processing).toBe('done')
    await tick(10_000)
    expect(api.getDocument).toHaveBeenCalledTimes(1)
  })

  it('polls once a second while queued or running and stops at done', async () => {
    vi.mocked(api.getDocument)
      .mockResolvedValueOnce(doc('queued'))
      .mockResolvedValueOnce(doc('running', { events: [{ at: 't', kind: 'ocr', message: 'Read total: 25,000' }] }))
      .mockResolvedValue(doc('done'))
    const { result } = renderHook(() => useJob('j1'))
    await tick(10)
    expect(api.getDocument).toHaveBeenCalledTimes(1)
    await tick(1000)
    expect(api.getDocument).toHaveBeenCalledTimes(2)
    expect(result.current.doc?.events?.[0].message).toBe('Read total: 25,000')
    await tick(1000)
    expect(result.current.doc?.processing).toBe('done')
    await tick(20_000)
    expect(api.getDocument).toHaveBeenCalledTimes(3)
  })

  it('stops at failed too', async () => {
    vi.mocked(api.getDocument).mockResolvedValueOnce(doc('running')).mockResolvedValue(doc('failed'))
    const { result } = renderHook(() => useJob('j1'))
    await tick(1010)
    expect(result.current.doc?.processing).toBe('failed')
    await tick(20_000)
    expect(api.getDocument).toHaveBeenCalledTimes(2)
  })

  it('stops polling when the page goes away', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc('running'))
    const { unmount } = renderHook(() => useJob('j1'))
    await tick(2010)
    const calls = vi.mocked(api.getDocument).mock.calls.length
    expect(calls).toBeGreaterThanOrEqual(2)
    unmount()
    await tick(20_000)
    expect(api.getDocument).toHaveBeenCalledTimes(calls)
  })

  it('does not poll without an id', async () => {
    renderHook(() => useJob(null))
    await tick(5000)
    expect(api.getDocument).not.toHaveBeenCalled()
  })

  it('retries a failed poll a few times, then reports it and stops', async () => {
    vi.mocked(api.getDocument).mockRejectedValue(new api.ApiError('Could not reach the server. Check your connection and try again.', 0))
    const { result } = renderHook(() => useJob('j1'))
    await tick(10)
    expect(result.current.error).toBeNull()
    await tick(10_000)
    expect(result.current.error).toMatch(/could not reach the server/i)
    const calls = vi.mocked(api.getDocument).mock.calls.length
    expect(calls).toBeGreaterThan(1)
    expect(calls).toBeLessThanOrEqual(6)
    await tick(20_000)
    expect(api.getDocument).toHaveBeenCalledTimes(calls)
  })

  it('survives one failed poll in the middle of a job', async () => {
    vi.mocked(api.getDocument)
      .mockResolvedValueOnce(doc('running'))
      .mockRejectedValueOnce(new api.ApiError('Request failed (502)', 502))
      .mockResolvedValue(doc('done'))
    const { result } = renderHook(() => useJob('j1'))
    await tick(5000)
    expect(result.current.error).toBeNull()
    expect(result.current.doc?.processing).toBe('done')
  })

  it('reports a missing document at once, without retrying', async () => {
    vi.mocked(api.getDocument).mockRejectedValue(new api.ApiError('Document not found.', 404))
    const { result } = renderHook(() => useJob('nope'))
    await tick(10)
    expect(result.current.error).toBe('Document not found.')
    await tick(10_000)
    expect(api.getDocument).toHaveBeenCalledTimes(1)
  })

  it('gives up after the time limit', async () => {
    vi.mocked(api.getDocument).mockResolvedValue(doc('running'))
    const { result } = renderHook(() => useJob('j1'))
    await tick(api.POLL_LIMIT_MS + 5000)
    expect(result.current.error).toMatch(/taking too long/i)
    const calls = vi.mocked(api.getDocument).mock.calls.length
    await tick(10_000)
    expect(api.getDocument).toHaveBeenCalledTimes(calls)
  })
})
