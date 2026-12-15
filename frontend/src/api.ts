import type { DocumentSummary, ExportFormat, RecoverResponse, ReviewInput, Sample, Stats } from './apitypes'
import { loadSettings, visionHeaders, type VisionSettings } from './settings'
import type { DocumentResult } from './types'

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function failure(response: Response): Promise<ApiError> {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return new ApiError(body.detail, response.status)
  } catch {
    // not JSON; fall through
  }
  return new ApiError(`Request failed (${response.status})`, response.status)
}

// The server sets the workspace cookie on the first response that arrives without one. Parallel first requests
// would each get a different cookie and the last would win, so the very first request goes out alone and the
// others wait for it (afterwards the cookie is in the browser and nothing waits).
let firstRequest: Promise<unknown> | null = null

async function attempt(url: string, init?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = init === undefined ? await fetch(url) : await fetch(url, init)
  } catch {
    throw new ApiError('Could not reach the server. Check your connection and try again.', 0)
  }
  if (!response.ok) throw await failure(response)
  return response
}

// Every call is same-origin: the workspace cookie travels with it. A refused connection becomes a plain sentence.
async function send(url: string, init?: RequestInit): Promise<Response> {
  if (firstRequest !== null) {
    await firstRequest
    return attempt(url, init)
  }
  const pending = attempt(url, init)
  firstRequest = pending.then(
    () => undefined,
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 0) firstRequest = null // never reached the server: no cookie yet
    },
  )
  return pending
}

async function json<T>(url: string, init?: RequestInit): Promise<T> {
  return (await send(url, init)).json()
}

export const uploadDocument = (file: File): Promise<DocumentResult> => {
  const form = new FormData()
  form.append('file', file)
  return json('/api/documents', { method: 'POST', body: form, headers: visionHeaders(loadSettings()) })
}

export const getDocument = (id: string): Promise<DocumentResult> => json(`/api/documents/${id}`)

export const listDocuments = (): Promise<DocumentSummary[]> => json('/api/documents')

export const getStats = (): Promise<Stats> => json('/api/stats')

export const listSamples = (): Promise<Sample[]> => json('/api/samples')

export const runSample = (name: string): Promise<DocumentResult> =>
  json(`/api/samples/${encodeURIComponent(name)}`, { method: 'POST', headers: visionHeaders(loadSettings()) })

// Retry the fields that still need review (all of them when none are named). The user's own vision settings travel as
// headers for this request only, exactly as on upload; the server never stores them.
export const recoverDocument = (
  id: string,
  fields?: string[],
  settings: VisionSettings = loadSettings(),
): Promise<RecoverResponse> =>
  json(`/api/documents/${id}/recover`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...visionHeaders(settings) },
    body: JSON.stringify(fields && fields.length > 0 ? { fields } : {}),
  })

export const reviewField = (id: string, field: string, body: ReviewInput): Promise<DocumentResult> =>
  json(`/api/documents/${id}/fields/${encodeURIComponent(field)}/review`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

export const removeReview = (id: string, field: string): Promise<DocumentResult> =>
  json(`/api/documents/${id}/fields/${encodeURIComponent(field)}/review`, { method: 'DELETE' })

export async function deleteDocument(id: string): Promise<void> {
  await send(`/api/documents/${id}`, { method: 'DELETE' })
}

export const deleteAll = (): Promise<{ deleted: number }> => json('/api/documents', { method: 'DELETE' })

export const imageUrl = (id: string) => `/api/documents/${id}/image`

export const exportUrl = (format: ExportFormat, id?: string) =>
  id ? `/api/documents/${id}/export?format=${format}` : `/api/export?format=${format}`

// The report as a file, fetched in the page so a failure can be explained (a bare download link fails silently). The file
// name is the server's when it is a plain name; anything with a path in it is replaced.
export async function fetchExport(format: ExportFormat, id?: string): Promise<{ blob: Blob; filename: string }> {
  const response = await send(exportUrl(format, id))
  const named = /filename="?([^";]+)"?/.exec(response.headers.get('Content-Disposition') ?? '')?.[1]
  const safe = named && /^[A-Za-z0-9._-]+$/.test(named) && !named.includes('..') ? named : `verix-report.${format}`
  return { blob: await response.blob(), filename: safe }
}
