import { AccountProvider } from './account'
import { Shell } from './components/Shell'
import { BatchProvider } from './batch'
import { AssistantPage } from './pages/AssistantPage'
import { AuditPage } from './pages/AuditPage'
import { BooksPage } from './pages/BooksPage'
import { BusinessPage } from './pages/BusinessPage'
import { DashboardPage } from './pages/DashboardPage'
import { DetailsPage } from './pages/DetailsPage'
import { HistoryPage } from './pages/HistoryPage'
import { HomePage } from './pages/HomePage'
import { LibraryPage } from './pages/LibraryPage'
import { LogsPage } from './pages/LogsPage'
import { MorePage } from './pages/MorePage'
import { OverviewPage } from './pages/OverviewPage'
import { ProfilePage } from './pages/ProfilePage'
import { ProfitPage } from './pages/ProfitPage'
import { ReportsPage } from './pages/ReportsPage'
import { ResultPage } from './pages/ResultPage'
import { SettingsPage } from './pages/SettingsPage'
import { TeamPage } from './pages/TeamPage'
import { UploadPage } from './pages/UploadPage'
import { navigate, useRoute } from './router'
import type { Route } from './router'
import { ToastProvider } from './toast'
import { WorkspaceProvider } from './workspace'

function Page({ route }: { route: Route }) {
  switch (route.name) {
    case 'upload':
      return <UploadPage onUploaded={(id) => navigate({ name: 'doc', id })} />
    case 'history':
      return <HistoryPage />
    case 'dashboard':
      return <DashboardPage />
    case 'team':
      return <TeamPage />
    case 'audit':
      return <AuditPage />
    case 'more':
      return <MorePage />
    case 'workspace':
      return <OverviewPage />
    case 'library':
      return <LibraryPage />
    case 'logs':
      return <LogsPage />
    case 'reports':
      return <ReportsPage />
    case 'settings':
      return <SettingsPage />
    case 'books':
      return <BooksPage key={route.group} group={route.group} />
    case 'business':
      return <BusinessPage />
    case 'profit':
      return <ProfitPage />
    case 'assistant':
      return <AssistantPage />
    case 'profile':
      return <ProfilePage />
    case 'doc':
      return <ResultPage key={route.id} docId={route.id} />
    case 'details':
      return <DetailsPage key={route.id} docId={route.id} />
    default:
      return <HomePage />
  }
}

export default function App() {
  const route = useRoute()
  return (
    <ToastProvider>
      <AccountProvider>
        <WorkspaceProvider>
          <BatchProvider>
            <Shell route={route}>
              <Page route={route} />
            </Shell>
          </BatchProvider>
        </WorkspaceProvider>
      </AccountProvider>
    </ToastProvider>
  )
}
