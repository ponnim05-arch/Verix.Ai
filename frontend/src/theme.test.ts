import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { THEME_KEY, resolveTheme, useTheme } from './theme'

beforeEach(() => localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

const prefersDark = (dark: boolean) =>
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: dark && query.includes('dark'), media: query }))

it('is light until the person chooses, whatever the system prefers', () => {
  prefersDark(true)
  expect(resolveTheme()).toBe('light')
})

it('keeps a stored choice', () => {
  prefersDark(true)
  localStorage.setItem(THEME_KEY, 'dark')
  expect(resolveTheme()).toBe('dark')
})

it('toggles, sets data-theme on the page and remembers the choice', () => {
  prefersDark(false)
  const { result } = renderHook(() => useTheme())
  expect(document.documentElement.dataset.theme).toBe('light')
  act(() => result.current[1]())
  expect(result.current[0]).toBe('dark')
  expect(document.documentElement.dataset.theme).toBe('dark')
  expect(localStorage.getItem(THEME_KEY)).toBe('dark')
})
