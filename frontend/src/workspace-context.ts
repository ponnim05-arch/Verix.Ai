import { createContext, useContext } from 'react'
import type { DocumentSummary, Stats } from './apitypes'

export interface WorkspaceState {
  loaded: boolean
  error: string | null
  summaries: DocumentSummary[] // newest first
  stats: Stats | null
  refresh: () => Promise<void>
}

const EMPTY: WorkspaceState = {
  loaded: false,
  error: null,
  summaries: [],
  stats: null,
  refresh: async () => {},
}

export const WorkspaceContext = createContext<WorkspaceState>(EMPTY)
export const useWorkspace = () => useContext(WorkspaceContext)
