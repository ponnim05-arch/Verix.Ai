import { useState } from 'react'
import type { DragEvent } from 'react'
import { uploadDocument } from '../api'

const ALLOWED = /\.(pdf|png|jpe?g)$/i

export function UploadPage({ onUploaded }: { onUploaded: (id: string) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handle(file: File | undefined) {
    if (!file) return
    if (!ALLOWED.test(file.name)) {
      setError('Unsupported file type. Use PDF, JPG, JPEG or PNG.')
      return
    }
    setError(null)
    setBusy(true)
    try {
      const result = await uploadDocument(file)
      onUploaded(result.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Upload failed.')
    } finally {
      setBusy(false)
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    void handle(e.dataTransfer.files[0])
  }

  return (
    <section className="card upload">
      <h1>Verify a document</h1>
      <p className="muted">VERIX reads each field, checks it, and tries to recover anything it cannot verify.</p>
      <input
        id="file-input"
        type="file"
        className="visually-hidden"
        accept=".pdf,.png,.jpg,.jpeg"
        onChange={(e) => void handle(e.target.files?.[0])}
      />
      <label
        htmlFor="file-input"
        className="dropzone"
        onDragOver={(e) => e.preventDefault()}
        onDrop={onDrop}
      >
        {busy ? 'Processing…' : 'Drag a PDF, JPG or PNG here, or choose a document'}
      </label>
      {error && <p role="alert" className="error">{error}</p>}
    </section>
  )
}
