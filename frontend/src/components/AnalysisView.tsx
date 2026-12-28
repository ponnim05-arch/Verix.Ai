import { STAGES, stageOf } from '../lib/progress'
import type { DocumentResult } from '../types'
import { FAILED_MESSAGE } from './LiveSteps'
import { CheckIcon, FileIcon } from './Icons'

// What a person sees while VERIX works: one ring and three plain steps. The full log is on the details page.
export function AnalysisView({ doc }: { doc: Pick<DocumentResult, 'processing' | 'events'> | null }) {
  if (doc?.processing === 'failed') return <p role="alert" className="form-error live-failed">{FAILED_MESSAGE}</p>
  const stage = stageOf(doc)
  return (
    <section className="analysis" aria-labelledby="analysis-title">
      <div className="ring" aria-hidden="true">
        <svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="54" className="ring-track" /><circle cx="60" cy="60" r="54" className="ring-arc" pathLength="100" /></svg>
        <FileIcon />
      </div>
      <h1 id="analysis-title">Checking your invoice</h1>
      <p className="lead">This usually takes a few seconds. Please keep this page open.</p>
      <ol className="stages">
        {STAGES.map((name, i) => (
          <li key={name} className={i < stage ? 'stage stage-done' : i === stage ? 'stage stage-now' : 'stage'} aria-current={i === stage ? 'step' : undefined}>
            <span className="stage-mark" aria-hidden="true">{i < stage ? <CheckIcon /> : null}</span>
            <span>{name}{i < stage && <span className="visually-hidden">, done</span>}</span>
          </li>
        ))}
      </ol>
      <p role="status" className="visually-hidden">Step {stage + 1} of {STAGES.length}: {STAGES[stage]}</p>
    </section>
  )
}
