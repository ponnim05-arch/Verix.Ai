import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { DocumentResult } from '../types'
import { FAILED_MESSAGE, LiveSteps } from './LiveSteps'

const doc = (processing: DocumentResult['processing'], events: DocumentResult['events'] = [], warnings: string[] = []): DocumentResult => ({
  id: 'j1', filename: 'a.png', fields: [], rule_results: [], processing, events, warnings,
})

describe('LiveSteps', () => {
  it('says it is waiting before the agent has started', () => {
    render(<LiveSteps doc={doc('queued')} />)
    expect(screen.getByRole('status')).toHaveTextContent('Waiting for the agent to start')
    expect(screen.queryByRole('list')).not.toBeInTheDocument()
  })

  it('shows the agent steps from the events, failed attempts included', () => {
    render(
      <LiveSteps
        doc={doc('running', [
          { at: '2026-12-17T10:00:00Z', kind: 'upload', message: 'Document uploaded and page 1 read' },
          { at: '2026-12-17T10:00:01Z', kind: 'recovery', field: 'total', message: "Total unclear -> enhanced image -> nothing read -> not verified" },
          { at: '2026-12-17T10:00:02Z', kind: 'recovery', field: 'total', message: "Total unclear -> re-read -> '25,000' -> verified" },
        ])}
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent('The agent is reading and checking the invoice')
    const steps = within(screen.getByRole('list')).getAllByRole('listitem')
    expect(steps).toHaveLength(3)
    expect(steps[1]).toHaveTextContent('Total unclear → enhanced image → nothing read → not verified')
    expect(steps[2]).toHaveTextContent("Total unclear → re-read → '25,000' → verified")
  })

  it('shows only a fixed error for a failed job, never the stored warning', () => {
    render(<LiveSteps doc={doc('failed', [], ['Processing failed at /srv/data/uploads/x.png'])} />)
    expect(screen.getByRole('alert')).toHaveTextContent(FAILED_MESSAGE)
    expect(screen.queryByText(/srv|uploads/)).not.toBeInTheDocument()
  })

  it('keeps the list bounded', () => {
    const events = Array.from({ length: 200 }, (_, i) => ({ at: 't', kind: 'recovery' as const, message: `step ${i}` }))
    render(<LiveSteps doc={doc('running', events)} />)
    expect(screen.getAllByRole('listitem').length).toBeLessThanOrEqual(40)
    expect(screen.getByText('step 199')).toBeInTheDocument()
  })
})
