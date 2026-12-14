import { loadSettings, visionHeaders } from './settings'
import type { DocumentResult } from './types'

async function failure(response: Response): Promise<Error> {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return new Error(body.detail)
  } catch {
    // not JSON; fall through
  }
  return new Error(`Request failed (${response.status})`)
}

export async function uploadDocument(file: File): Promise<DocumentResult> {
  const form = new FormData()
  form.append('file', file)
  const headers = visionHeaders(loadSettings())
  const response = await fetch('/api/documents', { method: 'POST', body: form, headers })
  if (!response.ok) throw await failure(response)
  return response.json()
}

export async function getDocument(id: string): Promise<DocumentResult> {
  const response = await fetch(`/api/documents/${id}`)
  if (!response.ok) throw await failure(response)
  return response.json()
}

export const imageUrl = (id: string) => `/api/documents/${id}/image`
