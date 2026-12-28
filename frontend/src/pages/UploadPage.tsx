import { useEffect, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { ApiError, listSamples, runSample, uploadDocument } from '../api'
import type { Sample } from '../apitypes'
import { AnalysisView } from '../components/AnalysisView'
import { InfoIcon, UploadIcon } from '../components/Icons'
import { checkFile } from '../lib/upload'
import { isWorking, useJob } from '../lib/useJob'
import { useWorkspace } from '../workspace-context'
import type { StartedJob } from '../api'

const GUIDANCE: Record<number, string> = {
  413: 'Choose a file under 15 MB, or scan at a lower resolution.',
  415: 'Use a PDF, JPG, JPEG or PNG file.',
  422: 'Check that the file opens and shows a readable invoice.',
  429: 'Wait a few minutes before trying again.',
  503: 'The service is not available right now. Try again in a moment.',
}

export function UploadPage({ onUploaded }: { onUploaded: (id: string) => void }) {
  const { refresh } = useWorkspace()
  const [starting, setStarting] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [error, setError] = useState<{ message: string; hint?: string } | null>(null)
  const [dragging, setDragging] = useState(false)
  const [samples, setSamples] = useState<Sample[] | null>(null)
  const [samplesFailed, setSamplesFailed] = useState(false)
  const mounted = useRef(true)
  const { doc, error: pollError } = useJob(jobId)
  const busy = starting || (jobId !== null && !pollError && (doc === null || isWorking(doc)))
  const opened = useRef<string | null>(null)

  useEffect(() => {
    mounted.current = true
    listSamples().then(setSamples).catch(() => setSamplesFailed(true))
    return () => {
      mounted.current = false
    }
  }, [])

  // The document opens once the agent is done; a failed job stays here with a fixed message.
  useEffect(() => {
    if (!doc || isWorking(doc) || opened.current === doc.id) return
    opened.current = doc.id
    void refresh()
    if (doc.processing !== 'failed') onUploaded(doc.id)
  }, [doc, refresh, onUploaded])

  async function run(start: () => Promise<StartedJob>) {
    setError(null)
    setJobId(null)
    setStarting(true)
    try {
      const job = await start()
      if (mounted.current) setJobId(job.id)
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      setError({ message: e instanceof Error ? e.message : 'Upload failed.', hint: GUIDANCE[status] })
    } finally {
      if (mounted.current) setStarting(false)
    }
  }

  function handle(file: File | undefined) {
    if (!file || busy) return
    const problem = checkFile(file)
    if (problem) return setError({ message: problem })
    void run(() => uploadDocument(file))
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    handle(e.dataTransfer.files[0])
  }

  if (jobId !== null && !pollError && doc?.processing !== 'failed') return <AnalysisView doc={doc} />

  return (
    <div className="check">
      <header className="check-head">
        <h1>Check if an invoice looks <em>genuine</em></h1>
        <p className="lead">Upload one invoice to check for signs of editing and unusual details.</p>
      </header>

      <section aria-label="Upload an invoice">
        <input
          id="file-input"
          type="file"
          className="visually-hidden"
          accept=".pdf,.png,.jpg,.jpeg"
          disabled={busy}
          onChange={(e) => { handle(e.target.files?.[0]); e.target.value = '' }}
        />
        <label
          htmlFor="file-input"
          className={`dropzone${dragging ? ' dragging' : ''}${busy ? ' busy' : ''}`}
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <UploadIcon />
          <span className="drop-title">Drag and drop your invoice here</span>
          <span className="drop-or">or</span>
          <span className="btn btn-primary btn-big">Choose Invoice</span>
          <span className="drop-sub">PDF, JPG or PNG, up to 15 MB</span>
        </label>
        <p className="upload-status" role="status" aria-live="polite">{starting && 'Sending your invoice...'}</p>
        {doc?.processing === 'failed' && <AnalysisView doc={doc} />}
        {pollError && <p role="alert" className="form-error upload-error">{pollError}</p>}
        {error && (
          <div role="alert" className="form-error upload-error">
            <p>{error.message}</p>
            {error.hint && <p className="hint">{error.hint}</p>}
          </div>
        )}
      </section>

      <p className="check-tip"><InfoIcon /> <span>Have the original PDF? Use that. Photos, screenshots and forwarded pictures hide most signs of editing.</span></p>

      <details className="samples">
        <summary>No invoice at hand? Try an example</summary>
        {samplesFailed && <p className="form-error">The examples could not be loaded.</p>}
        {samples === null && !samplesFailed && <p className="muted-text">Loading the examples.</p>}
        {samples && (
          <ul className="sample-list">
            {samples.map((s) => (
              <li key={s.name}>
                <div><strong>{s.title}</strong><p className="muted-text">{s.description}</p></div>
                <button type="button" className="btn btn-secondary" disabled={busy} aria-label={`Check example: ${s.title}`} onClick={() => void run(() => runSample(s.name))}>Check</button>
              </li>
            ))}
          </ul>
        )}
      </details>
    </div>
  )
}
