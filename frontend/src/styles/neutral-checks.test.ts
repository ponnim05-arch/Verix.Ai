/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const read = (name: string): string => readFileSync(`${process.cwd()}/src/styles/${name}`, 'utf8')
const components = read('components.css')
const pages = read('pages.css')

// Only the server's verified/recovered_verified status is ever green. A rule check that passed, a suggestion's check,
// a hint or a presence check is a result, not a verification, so it uses the ink tone.
const rule = (css: string, selector: string): string => {
  const start = css.indexOf(`${selector} {`)
  expect(start, `${selector} exists`).toBeGreaterThanOrEqual(0)
  return css.slice(start, css.indexOf('}', start))
}

describe('check results are not verified green', () => {
  it.each([
    { selector: '.check-passed', css: components },
    { selector: '.rt-result-passed', css: components },
    { selector: '.rule-ok .rule-mark', css: components },
    { selector: '.tl-rule-passed .tl-icon', css: pages },
  ])('$selector does not use the verified tokens', ({ css, selector }) => {
    expect(rule(css, selector)).not.toMatch(/verified/)
  })
})
