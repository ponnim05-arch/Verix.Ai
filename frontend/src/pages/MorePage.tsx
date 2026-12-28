import type { ReactNode } from 'react'
import {
  AssistantIcon, BooksIcon, BusinessIcon, LibraryIcon, LogsIcon, OverviewIcon, ProfileIcon, ProfitIcon, ReportsIcon, SettingsIcon,
} from '../components/Icons'
import { Link } from '../components/Link'
import type { Route } from '../router'

interface Tool { route: Route; name: string; what: string; icon: ReactNode }

const GROUPS: { title: string; tools: Tool[] }[] = [
  {
    title: 'Your invoices',
    tools: [
      { route: { name: 'library' }, name: 'Library', what: 'Search and filter everything VERIX has read, and download it all as a spreadsheet file.', icon: <LibraryIcon /> },
      { route: { name: 'workspace' }, name: 'Totals and files', what: 'How many details were read, corrected or not found, and your files in groups.', icon: <OverviewIcon /> },
      { route: { name: 'logs' }, name: 'Recovery logs', what: 'Every attempt VERIX made to read a blurred or missing value.', icon: <LogsIcon /> },
      { route: { name: 'reports' }, name: 'Reports', what: 'Reading results across all invoices, and delete everything.', icon: <ReportsIcon /> },
    ],
  },
  {
    title: 'Your business',
    tools: [
      { route: { name: 'books' }, name: 'Sales and purchases', what: 'Add many invoices at once and sort them into sales and purchases.', icon: <BooksIcon /> },
      { route: { name: 'business' }, name: 'Business report', what: 'Monthly totals, GST, customers and suppliers.', icon: <BusinessIcon /> },
      { route: { name: 'profit' }, name: 'Profit and loss', what: 'What you earned and spent.', icon: <ProfitIcon /> },
      { route: { name: 'assistant' }, name: 'Assistant', what: 'Ask questions about GST and your own invoices.', icon: <AssistantIcon /> },
      { route: { name: 'profile' }, name: 'Business profile', what: 'Your business name and GSTIN, so VERIX can tell a sale from a purchase.', icon: <ProfileIcon /> },
    ],
  },
  {
    title: 'Setup',
    tools: [{ route: { name: 'settings' }, name: 'Settings', what: 'Connect an AI reading service. VERIX works without one.', icon: <SettingsIcon /> }],
  },
]

export function MorePage() {
  return (
    <div className="narrow">
      <header className="page-head">
        <h1>More tools</h1>
        <p className="lead">You don’t need these to check an invoice.</p>
      </header>
      {GROUPS.map((group) => (
        <section key={group.title} className="tool-group" aria-label={group.title}>
          <h2>{group.title}</h2>
          <ul className="tool-list">
            {group.tools.map((t) => (
              <li key={t.name}>
                <Link to={t.route} className="tool">
                  {t.icon}
                  <span><strong>{t.name}</strong><span className="muted-text">{t.what}</span></span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
