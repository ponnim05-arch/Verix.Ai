import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { THEME_KEY, resolveTheme, useTheme } from './theme'

beforeEach(() => localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

const prefersDark = (dark: boolean) =>
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: dark && query.includes('dark'), media: query }))

it('follows the system preference until the person chooses', () => {
  prefersDark(true)
  expect(resolveTheme()).toBe('dark')
  prefersDark(false)
  expect(resolveTheme()).toBe('light')
})

it('a stored choice beats the system preference', () => {
  prefersDark(true)
  localStorage.setItem(THEME_KEY, 'light')
  expect(resolveTheme()).toBe('light')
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
