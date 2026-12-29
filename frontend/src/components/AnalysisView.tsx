import { failedChecks, STAGES, stageOf } from '../lib/progress'
import type { DocumentResult } from '../types'
import { FAILED_MESSAGE } from './LiveSteps'
import { AlertIcon, CheckIcon } from './Icons'

// What a person sees while VERIX works: the six real stages, each ticked when the server says that the next one began.
export function AnalysisView({ doc }: { doc: (Pick<DocumentResult, 'processing' | 'events'> & { filename?: string }) | null }) {
  if (doc?.processing === 'failed') return <p role="alert" className="form-error live-failed">{FAILED_MESSAGE}</p>
  const stage = stageOf(doc)
  const failed = failedChecks(doc)
  return (
    <section className="analysis" aria-labelledby="analysis-title">
      <h1 id="analysis-title">Checking your invoice</h1>
      {doc?.filename && <p className="analysis-file">{doc.filename}</p>}
      <ol className="stages">
        {STAGES.map((name, i) => {
          const state = i < stage ? 'done' : i === stage ? 'now' : 'later'
          return (
            <li key={name} className={`stage stage-${state}`} aria-current={state === 'now' ? 'step' : undefined}>
              <span className="stage-mark" aria-hidden="true">{state === 'done' ? <CheckIcon /> : i + 1}</span>
              <span className="stage-name">{name}</span>
              <span className="stage-state">{state === 'done' ? 'Done' : state === 'now' ? 'Working' : <span className="visually-hidden">Not started</span>}</span>
            </li>
          )
        })}
      </ol>
      {failed.length > 0 && (
        <div className="analysis-failed" role="status">
          <AlertIcon />
          <p>{failed.join(', ')} could not be completed. The other checks go on, and the result will say what is missing.</p>
        </div>
      )}
      <p className="analysis-note">A clear PDF takes a few seconds, a photo up to a minute or two. You can leave this page: the result will be in your History.</p>
      <p role="status" className="visually-hidden">Step {stage + 1} of {STAGES.length}: {STAGES[stage]}</p>
    </section>
  )
}
