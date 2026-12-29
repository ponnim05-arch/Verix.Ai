import { useEffect, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { ApiError, listAuthenticity, listSamples, runSample, sendDocument } from '../api'
import type { Sample, Verdict } from '../apitypes'
import { useBatch } from '../batch-context'
import type { BatchItem } from '../batch-context'
import { AnalysisView } from '../components/AnalysisView'
import { InfoIcon, LockIcon, PageIcon, UploadIcon } from '../components/Icons'
import { Link } from '../components/Link'
import { VerdictChip } from '../components/VerdictChip'
import { checkFile, fileSize } from '../lib/upload'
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
const MAX_FILES = 20

export function UploadPage({ onUploaded }: { onUploaded: (id: string) => void }) {
  const { refresh } = useWorkspace()
  const batch = useBatch()
  const [files, setFiles] = useState<File[]>([])
  const [starting, setStarting] = useState(false)
  const [sent, setSent] = useState<number | null>(null) // share of the bytes that reached the server
  const [jobId, setJobId] = useState<string | null>(null)
  const [error, setError] = useState<{ message: string; hint?: string } | null>(null)
  const [dragging, setDragging] = useState(false)
  const [samples, setSamples] = useState<Sample[] | null>(null)
  const [samplesFailed, setSamplesFailed] = useState(false)
  const mounted = useRef(true)
  const input = useRef<HTMLInputElement>(null)
  const { doc, error: pollError } = useJob(jobId)
  const busy = starting || (jobId !== null && !pollError && (doc === null || isWorking(doc)))
  const opened = useRef<string | null>(null)
  const checking = batch.items.filter((i) => i.section === undefined)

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
      if (mounted.current) setError({ message: e instanceof Error ? e.message : 'Upload failed.', hint: GUIDANCE[status] })
    } finally {
      if (mounted.current) {
        setStarting(false)
        setSent(null)
      }
    }
  }

  // Choosing only puts the file on the page. Nothing is sent before Start Analysis.
  function choose(list: FileList | null) {
    if (!list || list.length === 0 || busy) return
    const chosen = [...list]
    setJobId(null)
    if (chosen.length > MAX_FILES) return setError({ message: `Choose at most ${MAX_FILES} invoices at a time.` })
    const problems = chosen.flatMap((f) => { const p = checkFile(f); return p ? [chosen.length > 1 ? `${f.name}: ${p}` : p] : [] })
    if (problems.length > 0) return setError({ message: problems.join(' ') })
    setError(null)
    setFiles(chosen)
  }

  function start() {
    if (files.length === 0 || busy) return
    if (files.length > 1) {
      batch.add(files)
      return setFiles([])
    }
    setSent(0)
    void run(() => sendDocument(files[0], (share) => mounted.current && setSent(share)))
  }

  const remove = (file: File) => {
    setFiles((all) => all.filter((f) => f !== file))
    setError(null)
    setJobId(null)
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    choose(e.dataTransfer.files)
  }

  if (jobId !== null && !pollError && doc?.processing !== 'failed') return <AnalysisView doc={doc} />

  return (
    <div className="check">
      <header className="check-head">
        <h1>Check Your Invoice</h1>
        <p className="lead">Upload a single invoice to examine its authenticity and detect possible manipulation.</p>
      </header>

      <section aria-label="Upload an invoice" onDragOver={(e) => { e.preventDefault(); if (!busy) setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
        <input
          id="file-input"
          ref={input}
          type="file"
          multiple
          className="visually-hidden"
          accept=".pdf,.png,.jpg,.jpeg"
          disabled={busy}
          onChange={(e) => { choose(e.target.files); e.target.value = '' }}
        />
        {files.length === 0 ? (
          <label htmlFor="file-input" className={`dropzone${dragging ? ' dragging' : ''}${busy ? ' busy' : ''}`}>
            <UploadIcon />
            <span className="drop-title">Drag and drop your invoice here</span>
            <span className="drop-or">or</span>
            <span className="btn btn-primary btn-big">Choose Invoice</span>
            <span className="drop-sub">PDF, JPG, JPEG or PNG, up to 15 MB</span>
          </label>
        ) : (
          <div className={`chosen${dragging ? ' dragging' : ''}`}>
            <ul>
              {files.map((f) => (
                <li key={`${f.name}-${f.size}-${f.lastModified}`}>
                  <PageIcon size={32} />
                  <div className="chosen-file"><strong>{f.name}</strong><span className="muted-text">{fileSize(f.size)}</span></div>
                  <button type="button" className="btn btn-quiet" disabled={busy} aria-label={`Remove ${f.name}`} onClick={() => remove(f)}>Remove</button>
                </li>
              ))}
            </ul>
            {sent !== null && (
              <div className="sending">
                <progress max={100} value={Math.round(sent * 100)} aria-label="Upload" />
                <span role="status">{sent < 1 ? `Sending, ${Math.round(sent * 100)}%` : 'Received. Starting the analysis.'}</span>
              </div>
            )}
            <div className="chosen-actions">
              <button type="button" className="btn btn-primary btn-big" disabled={busy} onClick={start}>{files.length > 1 ? `Start Analysis of ${files.length} Invoices` : 'Start Analysis'}</button>
              <button type="button" className="btn btn-secondary btn-big" disabled={busy} onClick={() => input.current?.click()}>{files.length > 1 ? 'Choose others' : 'Replace file'}</button>
            </div>
            {files.length > 1 && <p className="muted-text">They are checked one after another. Each invoice gets its own result.</p>}
          </div>
        )}
        <p className="upload-status" role="status" aria-live="polite">{starting && sent === null && 'Starting the example.'}</p>
        {doc?.processing === 'failed' && <AnalysisView doc={doc} />}
        {pollError && <p role="alert" className="form-error upload-error">{pollError}</p>}
        {error && (
          <div role="alert" className="form-error upload-error">
            <p>{error.message}</p>
            {error.hint && <p className="hint">{error.hint}</p>}
          </div>
        )}
      </section>

      {checking.length > 0 && <Queue items={checking} finished={batch.finished} />}

      <ul className="check-notes">
        <li><LockIcon /> <span>Only you, or your organization, can open the result. The file itself is deleted after the check, and the result is stored encrypted.</span></li>
        <li><InfoIcon size={16} /> <span>Have the original PDF? Use that. Photos, screenshots and forwarded pictures hide most signs of editing.</span></li>
      </ul>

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

const STATES: Record<BatchItem['state'], string> = { waiting: 'Waiting', reading: 'Being checked', done: 'Checked', failed: 'Could not be checked' }

// Several invoices, one after another. Every row opens its own result; there is no result for all of them together.
function Queue({ items, finished }: { items: BatchItem[]; finished: number }) {
  const { refresh } = useWorkspace()
  const [verdicts, setVerdicts] = useState<Map<string, Verdict>>(new Map())
  useEffect(() => {
    let live = true
    void refresh()
    listAuthenticity().then((rows) => live && setVerdicts(new Map(rows.map((r) => [r.id, r.verdict])))).catch(() => {}) // the rows then simply say "Checked"
    return () => { live = false }
  }, [finished, refresh])
  return (
    <section className="queue" aria-labelledby="queue-title">
      <h2 id="queue-title">Your invoices</h2>
      <ul>
        {items.map((i) => {
          const verdict = i.id ? verdicts.get(i.id) : undefined
          return (
            <li key={i.key}>
              <span className="queue-name">{i.name}{i.note && <small>{i.note}</small>}</span>
              {i.state === 'done' && verdict ? <VerdictChip verdict={verdict} /> : <span className="muted-text">{STATES[i.state]}</span>}
              {i.id && i.state !== 'waiting' && <Link to={{ name: 'doc', id: i.id }} className="text-link">{i.state === 'done' ? 'Open result' : 'See progress'}</Link>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
