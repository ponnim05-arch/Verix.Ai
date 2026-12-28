import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { navigate, parseHash, routeHref, routeTitle, useRoute } from './router'

describe('parseHash', () => {
  it.each([
    ['', { name: 'overview' }],
    ['#/', { name: 'overview' }],
    ['#/upload', { name: 'upload' }],
    ['#/history', { name: 'history' }],
    ['#/authenticity', { name: 'history' }], // its address before the history page
    ['#/more', { name: 'more' }],
    ['#/workspace', { name: 'workspace' }],
    ['#/library', { name: 'library' }],
    ['#/logs', { name: 'logs' }],
    ['#/reports', { name: 'reports' }],
    ['#/settings', { name: 'settings' }],
    ['#/books', { name: 'books' }],
    ['#/books/unverified', { name: 'books', group: 'unverified' }],
    ['#/books/other', { name: 'overview' }],
    ['#/business', { name: 'business' }],
    ['#/profile', { name: 'profile' }],
    ['#/products', { name: 'overview' }], // the Products page is gone; an old link opens the overview
    ['#/profit', { name: 'profit' }],
    ['#/assistant', { name: 'assistant' }],
    ['#/doc/abc123', { name: 'doc', id: 'abc123' }],
    ['#/doc/abc123/details', { name: 'details', id: 'abc123' }],
  ])('%s', (hash, route) => expect(parseHash(hash)).toEqual(route))

  it('has no review route: it falls back to the overview like any unknown hash', () => {
    for (const hash of ['#/review', '#/review/abc', '#/doc/abc/review', '#/queue']) expect(parseHash(hash)).toEqual({ name: 'overview' })
  })

  it('sends anything unknown to the overview', () => {
    expect(parseHash('#/nope')).toEqual({ name: 'overview' })
    expect(parseHash('#/doc/')).toEqual({ name: 'overview' })
    expect(parseHash('#/doc/a/b')).toEqual({ name: 'overview' })
    expect(parseHash('#/doc/<script>')).toEqual({ name: 'overview' })
  })
})

it('builds a link for every route and round-trips it', () => {
  expect(routeHref({ name: 'doc', id: 'x1' })).toBe('#/doc/x1')
  expect(routeHref({ name: 'details', id: 'x1' })).toBe('#/doc/x1/details')
  expect(routeHref({ name: 'overview' })).toBe('#/')
  expect(parseHash(routeHref({ name: 'logs' }))).toEqual({ name: 'logs' })
})

it('names every page for the document title', () => {
  expect(routeTitle({ name: 'logs' })).toBe('Recovery logs')
  expect(routeTitle({ name: 'doc', id: 'x' })).toBe('Result')
})

describe('useRoute', () => {
  beforeEach(() => {
    window.location.hash = ''
  })

  it('follows navigation, back and forward', async () => {
    const { result } = renderHook(() => useRoute())
    expect(result.current).toEqual({ name: 'overview' })
    act(() => navigate({ name: 'library' }))
    await waitFor(() => expect(result.current).toEqual({ name: 'library' }))
    act(() => {
      window.location.hash = '#/doc/q9'
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    expect(result.current).toEqual({ name: 'doc', id: 'q9' })
  })
})
