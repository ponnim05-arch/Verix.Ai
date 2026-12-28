import { useEffect, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { ApiError, listSamples, runSample, uploadDocument } from '../api'
import type { Sample } from '../apitypes'
import { Link } from '../components/Link'
import { LiveSteps } from '../components/LiveSteps'
import { UploadIcon } from '../components/Icons'
import { checkFile } from '../lib/upload'
import { isWorking, useJob } from '../lib/useJob'
import { loadSettings } from '../settings'
import type { Provider } from '../settings'
import { useWorkspace } from '../workspace-context'
import type { StartedJob } from '../api'

const GUIDANCE: Record<number, string> = {
  413: 'Choose a file under 15 MB, or scan at a lower resolution.',
  415: 'Use a PDF, JPG, JPEG or PNG file.',
  422: 'Check that the file is a readable invoice, and that your vision settings are valid.',
  429: 'Wait a few minutes before trying again.',
  503: 'The service is not available right now. Try again in a moment.',
}

const PROVIDER_NAMES: Record<Provider, string> = {
  server: "the server's setting",
  none: 'off',
  openrouter: 'OpenRouter, with your key',
  nvidia: 'NVIDIA, with your key',
}

export function UploadPage({ onUploaded }: { onUploaded: (id: string) => void }) {
  const { refresh } = useWorkspace()
  const [starting, setStarting] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [error, setError] = useState<{ message: string; hint?: string } | null>(null)
  const [dragging, setDragging] = useState(false)
  const [samples, setSamples] = useState<Sample[] | null>(null)
  const [samplesFailed, setSamplesFailed] = useState(false)
  const settings = loadSettings()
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

  return (
    <>
      <header className="page-head">
        <h1>Check an invoice</h1>
        <p className="muted-text">Upload one invoice. VERIX looks for signs that it was changed, then reads each field and checks it.</p>
      </header>
      <div className="upload-grid">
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
            <span className="drop-title">Drop an invoice here</span>
            <span className="drop-sub">or choose a document. PDF, JPG or PNG, up to 15 MB.</span>
          </label>
          <div className="upload-status" role="status" aria-live="polite">
            {starting && (
              <>
                <span className="progress" aria-hidden="true"><i /></span>
                <span>Reading the invoice, checking totals...</span>
              </>
            )}
          </div>
          {jobId !== null && <LiveSteps doc={doc} />}
          {pollError && <p role="alert" className="form-error upload-error">{pollError}</p>}
          {error && (
            <div role="alert" className="form-error upload-error">
              <p>{error.message}</p>
              {error.hint && <p className="hint">{error.hint}</p>}
            </div>
          )}
        </section>

        <aside className="panel" aria-labelledby="samples-title">
          <h2 id="samples-title">Try a sample</h2>
          <p className="muted-text">Generated invoices that show how VERIX handles clean pages and damaged ones.</p>
          {samplesFailed && <p className="form-error">Samples could not be loaded.</p>}
          {samples === null && !samplesFailed && <p className="muted-text">Loading samples.</p>}
          {samples && (
            <ul className="sample-list">
              {samples.map((s) => (
                <li key={s.name}>
                  <div>
                    <strong>{s.title}</strong>
                    <p className="muted-text">{s.description}</p>
                  </div>
                  <button type="button" className="btn btn-secondary" disabled={busy} aria-label={`Run sample: ${s.title}`} onClick={() => void run(() => runSample(s.name))}>
                    Run sample
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="panel-foot vision-note">
            Vision provider: {PROVIDER_NAMES[settings.provider]}. With no key, fields the page cannot confirm are marked not recoverable.{' '}
            <Link to={{ name: 'settings' }} className="text-link">Change in settings</Link>
          </p>
        </aside>
      </div>
    </>
  )
}
