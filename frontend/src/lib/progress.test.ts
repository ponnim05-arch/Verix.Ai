import { expect, it } from 'vitest'
import type { DocumentResult } from '../types'
import { failedChecks, STAGES, STARTED, stageOf } from './progress'

type Events = NonNullable<DocumentResult['events']>
const event = (message: string, kind: Events[number]['kind'] = 'rule'): Events[number] => ({ at: 't', kind, message, field: null })

it('moves through the six stages on the server’s own lines, and never ahead of them', () => {
  expect(STAGES).toHaveLength(STARTED.length + 1)
  expect(stageOf(null)).toBe(0)
  const events = [event('Uploaded', 'upload'), event('Total read', 'ocr'), event('Totals -> passed')]
  expect(stageOf({ events })).toBe(0)
  STARTED.forEach((line, i) => {
    events.push(event(line))
    expect(stageOf({ events })).toBe(i + 1)
  })
})

it('names a check that broke off', () => {
  expect(failedChecks({ events: [event('QR code and IRN: this check failed. The other checks went on.'), event(STARTED[0])] })).toEqual(['QR code and IRN'])
  expect(failedChecks(null)).toEqual([])
})
