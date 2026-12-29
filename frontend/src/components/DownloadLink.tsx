import { useRef, useState } from 'react'
import type { MouseEvent, ReactNode } from 'react'
import { exportUrl, fetchExport } from '../api'
import type { ExportFormat } from '../apitypes'

interface Props {
  format: ExportFormat | 'zip'
  id?: string // a single document; omitted for the whole library
  url?: string // another export than a document's or the library's
  className?: string
  children: ReactNode
}

// A same-origin download link. With scripts it fetches the file itself so that a failure (a 503, a lost connection) shows a
// sentence instead of a browser's silent "failed" download; without them the link still downloads.
export function DownloadLink({ format, id, url = exportUrl(format as ExportFormat, id), className = 'btn btn-secondary', children }: Props) {
  const busy = useRef(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function download(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault()
    if (busy.current) return
    busy.current = true
    setWorking(true)
    setError(null)
    try {
      const { blob, filename } = await fetchExport(format, url)
      const made = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = made
      anchor.download = filename
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(made), 10_000)
    } catch (e) {
      setError(`The ${format.toUpperCase()} file could not be made. ${e instanceof Error ? e.message : 'Try again in a moment.'}`)
    } finally {
      busy.current = false
      setWorking(false)
    }
  }

  return (
    <>
      <a className={className} href={url} download aria-busy={working ? true : undefined} onClick={(e) => void download(e)}>
        {children}
      </a>
      {error && <span role="alert" className="form-error download-error">{error}</span>}
    </>
  )
}
