import { useSyncExternalStore } from 'react'
import { GROUPS } from './lib/groups'
import type { Group } from './lib/groups'

export type Route =
  | { name: 'overview' }
  | { name: 'upload' }
  | { name: 'history' }
  | { name: 'dashboard' }
  | { name: 'team' }
  | { name: 'audit' }
  | { name: 'more' }
  | { name: 'workspace' }
  | { name: 'library' }
  | { name: 'logs' }
  | { name: 'reports' }
  | { name: 'settings' }
  | { name: 'books'; group?: Group }
  | { name: 'business' }
  | { name: 'profile' }
  | { name: 'profit' }
  | { name: 'assistant' }
  | { name: 'doc'; id: string }
  | { name: 'details'; id: string } // everything VERIX did with one invoice

const SIMPLE: Record<string, Route> = {
  '': { name: 'overview' },
  upload: { name: 'upload' },
  history: { name: 'history' },
  authenticity: { name: 'history' }, // its address before the history page
  dashboard: { name: 'dashboard' },
  team: { name: 'team' },
  audit: { name: 'audit' },
  more: { name: 'more' },
  workspace: { name: 'workspace' },
  library: { name: 'library' },
  logs: { name: 'logs' },
  reports: { name: 'reports' },
  settings: { name: 'settings' },
  books: { name: 'books' },
  business: { name: 'business' },
  profile: { name: 'profile' },
  profit: { name: 'profit' },
  assistant: { name: 'assistant' },
}
const ID = /^[A-Za-z0-9_-]+$/
const OVERVIEW: Route = { name: 'overview' }

export function parseHash(hash: string): Route {
  const path = hash.replace(/^#\/?/, '')
  if (path in SIMPLE) return SIMPLE[path]
  const parts = path.split('/')
  if (parts.length === 2 && parts[0] === 'doc' && ID.test(parts[1])) return { name: 'doc', id: parts[1] }
  if (parts.length === 3 && parts[0] === 'doc' && ID.test(parts[1]) && parts[2] === 'details') return { name: 'details', id: parts[1] }
  if (parts.length === 2 && parts[0] === 'books' && parts[1] in GROUPS) return { name: 'books', group: parts[1] as Group }
  return OVERVIEW
}

export function routeHref(route: Route): string {
  switch (route.name) {
    case 'overview':
      return '#/'
    case 'doc':
      return `#/doc/${route.id}`
    case 'details':
      return `#/doc/${route.id}/details`
    case 'books':
      return route.group ? `#/books/${route.group}` : '#/books'
    default:
      return `#/${route.name}`
  }
}

const TITLES: Record<Route['name'], string> = {
  overview: 'Home',
  upload: 'Check an invoice',
  history: 'History',
  dashboard: 'Dashboard',
  team: 'Organization',
  audit: 'Audit trail',
  more: 'More tools',
  workspace: 'Totals and files',
  library: 'Library',
  logs: 'Recovery logs',
  reports: 'Reports',
  settings: 'Settings',
  books: 'Sales and purchases',
  business: 'Business report',
  profile: 'Business profile',
  profit: 'Profit and loss',
  assistant: 'Assistant',
  doc: 'Result',
  details: 'Full details',
}

export const routeTitle = (route: Route) => TITLES[route.name]

export function navigate(route: Route): void {
  window.location.hash = routeHref(route)
}

// The snapshot is the hash string, so React compares by value and does not re-render for the same page.
const subscribe = (notify: () => void) => {
  window.addEventListener('hashchange', notify)
  return () => window.removeEventListener('hashchange', notify)
}
const snapshot = () => window.location.hash

export function useRoute(): Route {
  return parseHash(useSyncExternalStore(subscribe, snapshot, () => ''))
}
