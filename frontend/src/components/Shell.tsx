import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { routeHref, routeTitle } from '../router'
import type { Route } from '../router'
import { useTheme } from '../theme'
import {
  AssistantIcon, BooksIcon, BusinessIcon, CloseIcon, LibraryIcon, LockIcon, LogsIcon, MenuIcon, MoonIcon, OverviewIcon, ProductsIcon, ProfileIcon, ProfitIcon, ReportsIcon, SettingsIcon, SunIcon, UploadIcon,
} from './Icons'

interface NavItem { route: Route; label: string; icon: ReactNode }

const NAV: { title: string; items: NavItem[] }[] = [
  {
    title: 'Invoices',
    items: [
      { route: { name: 'overview' }, label: 'Overview', icon: <OverviewIcon /> },
      { route: { name: 'upload' }, label: 'Upload', icon: <UploadIcon /> },
      { route: { name: 'library' }, label: 'Library', icon: <LibraryIcon /> },
      { route: { name: 'logs' }, label: 'Recovery logs', icon: <LogsIcon /> },
      { route: { name: 'reports' }, label: 'Reports', icon: <ReportsIcon /> },
    ],
  },
  {
    title: 'Business',
    items: [
      { route: { name: 'books' }, label: 'Sales and purchases', icon: <BooksIcon /> },
      { route: { name: 'business' }, label: 'Business report', icon: <BusinessIcon /> },
      { route: { name: 'profit' }, label: 'Profit and departments', icon: <ProfitIcon /> },
      { route: { name: 'products' }, label: 'Products', icon: <ProductsIcon /> },
      { route: { name: 'assistant' }, label: 'Assistant', icon: <AssistantIcon /> },
      { route: { name: 'profile' }, label: 'Business profile', icon: <ProfileIcon /> },
    ],
  },
  { title: 'App', items: [{ route: { name: 'settings' }, label: 'Settings', icon: <SettingsIcon /> }] },
]

// A document page belongs to the library in the navigation.
const section = (route: Route): Route['name'] => (route.name === 'doc' ? 'library' : route.name)

export function Wordmark() {
  return (
    <span className="wordmark">
      <span className="wordmark-bar" aria-hidden="true"><i /><i /><i /></span>
      VERIX
    </span>
  )
}

export function Shell({ route, children }: { route: Route; children: ReactNode }) {
  const [theme, toggleTheme] = useTheme()
  const [open, setOpen] = useState(false)
  const main = useRef<HTMLElement>(null)
  const menu = useRef<HTMLButtonElement>(null)
  const first = useRef<HTMLAnchorElement>(null)
  const arrived = useRef(false)
  const key = route.name === 'doc' ? `doc/${route.id}` : route.name

  const title = routeTitle(route)
  useEffect(() => {
    document.title = `${title} - VERIX`
    if (arrived.current) main.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
    arrived.current = true
  }, [key, title])

  useEffect(() => {
    if (!open) return
    first.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        menu.current?.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  const active = section(route)
  return (
    <div className="shell">
      <a className="skip-link" href="#main" onClick={(e) => { e.preventDefault(); main.current?.focus() }}>Skip to content</a>
      <header className="topbar">
        <button ref={menu} type="button" className="icon-btn" aria-label="Open menu" aria-expanded={open} aria-controls="sidenav" onClick={() => setOpen(true)}>
          <MenuIcon />
        </button>
        <Wordmark />
      </header>
      {open && <div className="scrim" onClick={() => setOpen(false)} aria-hidden="true" />}
      <aside id="sidenav" className={`sidebar${open ? ' open' : ''}`}>
        <div className="sidebar-head">
          <a href="#/" className="brand" aria-label="VERIX, home"><Wordmark /></a>
          <button type="button" className="icon-btn sidebar-close" aria-label="Close menu" onClick={() => { setOpen(false); menu.current?.focus() }}>
            <CloseIcon />
          </button>
        </div>
        <nav aria-label="Main">
          {NAV.map((group, g) => (
            <div key={group.title} className="nav-group" role="group" aria-label={group.title}>
              {g < 2 && <p className="nav-title" aria-hidden="true">{group.title}</p>}
              <ul>
                {group.items.map((item, i) => {
                  const current = item.route.name === active
                  return (
                    <li key={item.route.name}>
                      <a
                        ref={g === 0 && i === 0 ? first : undefined}
                        href={routeHref(item.route)}
                        className="nav-link"
                        onClick={() => setOpen(false)}
                        aria-current={current ? 'page' : undefined}
                      >
                        {item.icon}
                        <span>{item.label}</span>
                      </a>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button type="button" className="theme-toggle" role="switch" aria-checked={theme === 'dark'} onClick={toggleTheme}>
            {theme === 'dark' ? <MoonIcon /> : <SunIcon />}
            <span>Dark theme</span>
            <span className="switch" aria-hidden="true"><i /></span>
          </button>
          <p className="lock-note"><LockIcon /> Encrypted at rest</p>
        </div>
      </aside>
      <main id="main" ref={main} tabIndex={-1}>
        <div className="page">{children}</div>
      </main>
    </div>
  )
}
