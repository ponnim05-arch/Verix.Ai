import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { useAccount } from '../account-context'
import { routeHref, routeTitle } from '../router'
import type { Route } from '../router'
import { useTheme } from '../theme'
import { PersonIcon } from './Icons'
import { Link } from './Link'
import { Logo } from './Logo'

const NAV: { route: Route; label: string }[] = [
  { route: { name: 'overview' }, label: 'Home' },
  { route: { name: 'upload' }, label: 'Check Invoice' },
  { route: { name: 'dashboard' }, label: 'Dashboard' },
  { route: { name: 'history' }, label: 'History' },
]

// An open result belongs to the history; a tool belongs to "More tools".
const section = (route: Route): Route['name'] => {
  if (route.name === 'doc' || route.name === 'details') return 'history'
  if (route.name === 'team' || route.name === 'audit') return 'team'
  return NAV.some((n) => n.route.name === route.name) ? route.name : 'more'
}

export function Shell({ route, children }: { route: Route; children: ReactNode }) {
  const [theme, toggleTheme] = useTheme()
  const { session, team } = useAccount()
  const main = useRef<HTMLElement>(null)
  const arrived = useRef(false)
  const key = route.name === 'doc' || route.name === 'details' ? `${route.name}/${route.id}` : route.name
  const title = routeTitle(route)

  useEffect(() => {
    document.title = `${title} - VERIX`
    if (arrived.current) main.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
    arrived.current = true
  }, [key, title])

  const active = section(route)
  const shared = team?.space === 'organization' ? team.organization?.name : null
  const account = shared ?? session?.email ?? (session?.available && !session.signed_in ? 'Sign In' : 'Organization')
  return (
    <div className="shell">
      <a className="skip-link" href="#main" onClick={(e) => { e.preventDefault(); main.current?.focus() }}>Skip to content</a>
      <header className="site-head">
        <div className="site-head-in">
          <a href="#/" className="brand" aria-label="VERIX, home"><Logo /></a>
          <nav aria-label="Main">
            <ul>
              {NAV.map((item) => (
                <li key={item.label}>
                  <a href={routeHref(item.route)} className="nav-link" aria-current={item.route.name === active ? 'page' : undefined}>{item.label}</a>
                </li>
              ))}
            </ul>
          </nav>
          <a href={routeHref({ name: 'team' })} className="account-link" aria-current={active === 'team' ? 'page' : undefined}>
            <PersonIcon /><span>{account}</span>
            {team?.organization?.state === 'invited' && <span className="account-new">Invitation</span>}
          </a>
        </div>
      </header>
      <main id="main" ref={main} tabIndex={-1}>
        <div className="page">{children}</div>
      </main>
      <footer className="site-foot">
        <div className="site-foot-in">
          <p>Your original file is deleted after the check. The result is stored encrypted.</p>
          <ul>
            <li><Link to={{ name: 'more' }} className="foot-link" aria-current={active === 'more' && route.name !== 'settings' ? 'page' : undefined}>More tools</Link></li>
            <li><Link to={{ name: 'settings' }} className="foot-link" aria-current={route.name === 'settings' ? 'page' : undefined}>Settings</Link></li>
            <li>
              <button type="button" className="foot-link" role="switch" aria-checked={theme === 'dark'} onClick={toggleTheme}>
                Dark theme: {theme === 'dark' ? 'on' : 'off'}
              </button>
            </li>
          </ul>
        </div>
      </footer>
    </div>
  )
}
