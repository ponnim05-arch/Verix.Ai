import type {
  AuditLine, AuditTrail, Authenticity, BusinessEntry, BusinessReport, DocumentKind, DocumentSummary, Expense, ExportFormat, GstAnswer, ImportResult,
  Decision, Insight, RecordsAnswer, Profile, ProfitReport, Review, ReviewView, Role, Sample, SearchResult, Section, ServiceParts, Session, Stats, Team,
  VerdictSummary,
} from './apitypes'
import { loadSettings, visionHeaders } from './settings'
import type { DocumentResult, Processing as ProcessingState } from './types'

export class ApiError extends Error {
  status: number
  retryAfter: number // seconds the server asked to wait, 0 when it did not say
  constructor(message: string, status: number, retryAfter = 0) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfter = retryAfter
  }
}

const OLD_SERVER = 'An older version of VERIX is answering this page. If VERIX was just updated, try again in a few minutes. On your own computer, close every VERIX window and start it again.'

async function failure(response: Response): Promise<ApiError> {
  const wait = Number(response.headers?.get('Retry-After')) || 0
  try {
    const body = await response.json()
    // The framework's own words for an address it does not know; VERIX's messages name what is missing.
    if (response.status === 404 && body.detail === 'Not Found') return new ApiError(OLD_SERVER, 404)
    if (typeof body.detail === 'string') return new ApiError(body.detail, response.status, wait)
  } catch {
    // not JSON; fall through
  }
  return new ApiError(`Request failed (${response.status})`, response.status, wait)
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

export const getDocument = (id: string): Promise<DocumentResult> => json(`/api/documents/${id}`)

// An upload answers 202 with only the id: the agent reads and heals the document in the background. The page follows
// the job (see lib/useJob) by polling the document, so these calls only start it.
export const POLL_MS = 1000
export const POLL_LIMIT_MS = 5 * 60 * 1000

export interface StartedJob {
  id: string
  processing: ProcessingState
}

export async function uploadDocument(file: File, section?: Section): Promise<StartedJob> {
  const form = new FormData()
  form.append('file', file)
  if (section) form.append('section', section)
  return json('/api/documents', { method: 'POST', body: form, headers: visionHeaders(loadSettings()) })
}

// The same upload with its progress (0 to 1, of the bytes really sent). fetch cannot report that, so this one uses XMLHttpRequest.
export async function sendDocument(file: File, onProgress: (share: number) => void): Promise<StartedJob> {
  if (firstRequest !== null) await firstRequest
  else await getSession() // the workspace cookie must be there first
  const form = new FormData()
  form.append('file', file)
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest()
    request.open('POST', '/api/documents')
    for (const [name, value] of Object.entries(visionHeaders(loadSettings()))) request.setRequestHeader(name, value)
    request.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    request.onerror = () => reject(new ApiError('Could not reach the server. Check your connection and try again.', 0))
    request.onload = () => {
      const response = new Response(request.responseText, { status: request.status, headers: { 'Retry-After': request.getResponseHeader('Retry-After') ?? '' } })
      if (response.ok) response.json().then(resolve, reject)
      else failure(response).then(reject, reject)
    }
    request.send(form)
  })
}

export const listDocuments = (): Promise<DocumentSummary[]> => json('/api/documents')

export const getStats = (): Promise<Stats> => json('/api/stats')

export const listSamples = (): Promise<Sample[]> => json('/api/samples')

export const runSample = (name: string): Promise<StartedJob> =>
  json(`/api/samples/${encodeURIComponent(name)}`, { method: 'POST', headers: visionHeaders(loadSettings()) })

export async function deleteDocument(id: string): Promise<void> {
  await send(`/api/documents/${id}`, { method: 'DELETE' })
}

export const deleteAll = (): Promise<{ deleted: number }> => json('/api/documents', { method: 'DELETE' })

export const imageUrl = (id: string) => `/api/documents/${id}/image`

export const getAuthenticity = (id: string): Promise<Authenticity> => json(`/api/documents/${id}/authenticity`)

export const listAuthenticity = (): Promise<VerdictSummary[]> => json('/api/authenticity')

export const evidenceUrl = (id: string, name: string) => `/api/documents/${id}/evidence/${encodeURIComponent(name)}`

export const authenticityReportUrl = (id: string) => `/api/documents/${id}/authenticity/report`

export const evidencePackUrl = (id: string) => `/api/documents/${id}/authenticity/evidence-pack`

export const getServiceParts = async (): Promise<ServiceParts> => (await json<{ parts: ServiceParts }>('/api/status')).parts

export const exportUrl = (format: ExportFormat, id?: string) =>
  id ? `/api/documents/${id}/export?format=${format}` : `/api/export?format=${format}`

// The report as a file, fetched in the page so a failure can be explained (a bare download link fails silently). The file
// name is the server's when it is a plain name; anything with a path in it is replaced.
export async function fetchExport(format: ExportFormat | 'zip', url: string): Promise<{ blob: Blob; filename: string }> {
  const response = await send(url)
  const named = /filename="?([^";]+)"?/.exec(response.headers.get('Content-Disposition') ?? '')?.[1]
  const safe = named && /^[A-Za-z0-9._-]+$/.test(named) && !named.includes('..') ? named : `verix-report.${format}`
  return { blob: await response.blob(), filename: safe }
}

const put = (body: unknown): RequestInit => ({
  method: 'PUT', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' },
})

export const getSession = (): Promise<Session> => json('/api/session')

export async function signOut(): Promise<void> {
  await send('/api/session', { method: 'DELETE' })
}

export const getProfile = async (): Promise<Profile | null> => (await json<{ profile: Profile | null }>('/api/business/profile')).profile

export const saveProfile = async (profile: Profile): Promise<Profile> =>
  (await json<{ profile: Profile }>('/api/business/profile', put(profile))).profile

export const listEntries = (): Promise<BusinessEntry[]> => json('/api/business/entries')

// Where a document belongs and what it is. Only what is given changes; a value read from the page never can.
export async function setBusiness(id: string, change: { section?: Section | null; kind?: DocumentKind; currency?: string }): Promise<void> {
  await send(`/api/documents/${id}/business`, put(change))
}

export const getReport = (year?: number): Promise<BusinessReport> =>
  json(year === undefined ? '/api/business/report' : `/api/business/report?year=${year}`)

export const reportExportUrl = (format: 'pdf' | 'csv', year: number) => `/api/business/report/export?format=${format}&year=${year}`

const post = (body: unknown, headers: Record<string, string> = {}): RequestInit => ({
  method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json', ...headers },
})
const ofYear = (path: string, year?: number) => (year === undefined ? path : `${path}?year=${year}`)

export async function importSpreadsheet(file: File, section: Section): Promise<ImportResult> {
  const form = new FormData()
  form.append('file', file)
  form.append('section', section)
  return json('/api/business/import', { method: 'POST', body: form })
}

export async function joinProducts(keys: string[], name: string): Promise<void> {
  await send('/api/business/products', put({ keys, name }))
}

export async function separateProduct(id: string): Promise<void> {
  await send(`/api/business/products/${id}`, { method: 'DELETE' })
}

export async function keepApart(keys: [string, string]): Promise<void> {
  await send('/api/business/products/apart', post({ keys }))
}

export const getProfit = (year?: number): Promise<ProfitReport> => json(ofYear('/api/business/profit', year))

export const profitExportUrl = (format: 'pdf' | 'csv', year: number) => `/api/business/profit/export?format=${format}&year=${year}`

export const getInsights = async (year?: number): Promise<Insight[]> =>
  (await json<{ sentences: Insight[] }>(ofYear('/api/business/insights', year))).sentences

export const listExpenses = (): Promise<Expense[]> => json('/api/business/expenses')

export const addExpense = (expense: Omit<Expense, 'id'>): Promise<Expense> => json('/api/business/expenses', post(expense))

export async function deleteExpense(id: string): Promise<void> {
  await send(`/api/business/expenses/${id}`, { method: 'DELETE' })
}

// A question goes with the person's own AI key, exactly like an upload; the server uses it for this call only.
export const askBusiness = (question: string): Promise<RecordsAnswer> => json('/api/business/ask', post({ question }, visionHeaders(loadSettings())))

// --- reviews, the audit trail and the organization
export const getReview = (id: string): Promise<ReviewView> => json(`/api/documents/${id}/review`)
export const decideReview = (id: string, decision: Decision, note: string): Promise<Review> => json(`/api/documents/${id}/review`, post({ decision, note }))
export const requestReview = (id: string, note: string): Promise<Review> => json(`/api/documents/${id}/review/request`, post({ note }))
export const getAudit = (): Promise<AuditTrail> => json('/api/audit')
export const getDocumentAudit = (id: string): Promise<AuditLine[]> => json(`/api/documents/${id}/audit`)
export const auditCsvUrl = '/api/audit?format=csv'
export const getTeam = (): Promise<Team> => json('/api/team')
export const createTeam = (name: string): Promise<Team> => json('/api/team', post({ name }))
export const answerInvitation = (accept: boolean): Promise<Team> => json('/api/team/invitation', post({ accept }))
export const inviteMember = (email: string, role: Role): Promise<Team> => json('/api/team/members', post({ email, role }))
export const changeRole = (email: string, role: Role): Promise<Team> => json(`/api/team/members/${encodeURIComponent(email)}`, put({ role }))
export const removeMember = (email: string): Promise<Team> => json(`/api/team/members/${encodeURIComponent(email)}`, { method: 'DELETE' })
export async function chooseSpace(space: Team['space']): Promise<void> {
  await send('/api/team/space', put({ space }))
}

export const askGst = (question: string): Promise<GstAnswer> => json('/api/gst/ask', post({ question }, visionHeaders(loadSettings())))
export const searchInvoices = (question: string): Promise<SearchResult> => json('/api/business/search', post({ question }))
