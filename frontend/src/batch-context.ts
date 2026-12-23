import { createContext, useContext } from 'react'
import type { Section } from './apitypes'

export interface BatchItem {
  key: number
  name: string
  section: Section
  state: 'waiting' | 'reading' | 'done' | 'failed'
  note?: string
}

export interface Batch {
  items: BatchItem[]
  busy: boolean
  finished: number // grows by one each time a file ends, so a page knows when to load again
  add: (files: File[], section: Section) => void
}

export const BatchContext = createContext<Batch>({ items: [], busy: false, finished: 0, add: () => {} })
export const useBatch = () => useContext(BatchContext)
