import { createContext, useContext } from 'react'
import type { DocumentSummary, Stats } from './apitypes'
import type { DocumentResult } from './types'

export const MAX_REVIEW_DOCS = 50

export interface WorkspaceState {
  loaded: boolean
  error: string | null
  summaries: DocumentSummary[] // newest first
  stats: Stats | null
  reviewDocs: DocumentResult[] // documents with fields that need review (at most 50)
  capped: boolean // more documents need review than the queue loads
  pending: number // needs_review fields nobody has reviewed yet, in reviewDocs
  reviewed: number // needs_review fields a person has reviewed, in reviewDocs
  refresh: () => Promise<void>
  applyDocument: (doc: DocumentResult) => void
}

const EMPTY: WorkspaceState = {
  loaded: false,
  error: null,
  summaries: [],
  stats: null,
  reviewDocs: [],
  capped: false,
  pending: 0,
  reviewed: 0,
  refresh: async () => {},
  applyDocument: () => {},
}

export const WorkspaceContext = createContext<WorkspaceState>(EMPTY)
export const useWorkspace = () => useContext(WorkspaceContext)

