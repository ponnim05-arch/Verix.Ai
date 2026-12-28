import { expect, it } from 'vitest'
import type { DocumentResult } from '../types'
import { EDITING_STARTED, stageOf } from './progress'

type Events = NonNullable<DocumentResult['events']>
const event = (kind: Events[number]['kind'], message: string, field: string | null = null): Events[number] => ({ at: 't', kind, message, field })

it('moves through the three stages on the job’s own events, and never ahead of them', () => {
  expect(stageOf(null)).toBe(0)
  expect(stageOf({ events: [event('upload', 'Uploaded'), event('ocr', 'Reading the page')] })).toBe(0)
  const reading = [event('ocr', 'Total read', 'total')]
  expect(stageOf({ events: reading })).toBe(1)
  expect(stageOf({ events: [...reading, event('rule', 'Totals -> passed')] })).toBe(1)
  expect(stageOf({ events: [...reading, event('rule', EDITING_STARTED)] })).toBe(2)
})
