import type { ReactNode } from 'react'
import { routeHref } from '../router'
import type { Route } from '../router'

// Navigation is a link (so it can be opened, copied and tabbed to); it can look like a button.
export function Link({ to, className, children, ...rest }: { to: Route; className?: string; children: ReactNode } & Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, 'href'>) {
  return <a href={routeHref(to)} className={className} {...rest}>{children}</a>
}
