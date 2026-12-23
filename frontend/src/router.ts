import { useSyncExternalStore } from 'react'

export type Route =
  | { name: 'overview' }
  | { name: 'upload' }
  | { name: 'library' }
  | { name: 'logs' }
  | { name: 'reports' }
  | { name: 'settings' }
  | { name: 'books' }
  | { name: 'business' }
  | { name: 'profile' }
  | { name: 'products' }
  | { name: 'profit' }
  | { name: 'assistant' }
  | { name: 'doc'; id: string }

const SIMPLE: Record<string, Route> = {
  '': { name: 'overview' },
  upload: { name: 'upload' },
  library: { name: 'library' },
  logs: { name: 'logs' },
  reports: { name: 'reports' },
  settings: { name: 'settings' },
  books: { name: 'books' },
  business: { name: 'business' },
  profile: { name: 'profile' },
  products: { name: 'products' },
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
  return OVERVIEW
}

export function routeHref(route: Route): string {
  switch (route.name) {
    case 'overview':
      return '#/'
    case 'doc':
      return `#/doc/${route.id}`
    default:
      return `#/${route.name}`
  }
}

const TITLES: Record<Route['name'], string> = {
  overview: 'Overview',
  upload: 'Check an invoice',
  library: 'Library',
  logs: 'Recovery logs',
  reports: 'Reports',
  settings: 'Settings',
  books: 'Sales and purchases',
  business: 'Business report',
  profile: 'Business profile',
  products: 'Products',
  profit: 'Profit and departments',
  assistant: 'Assistant',
  doc: 'Document',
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
