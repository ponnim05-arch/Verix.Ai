import { Shell } from './components/Shell'
import { BatchProvider } from './batch'
import { AssistantPage } from './pages/AssistantPage'
import { AuthenticityPage } from './pages/AuthenticityPage'
import { BooksPage } from './pages/BooksPage'
import { BusinessPage } from './pages/BusinessPage'
import { LibraryPage } from './pages/LibraryPage'
import { LogsPage } from './pages/LogsPage'
import { OverviewPage } from './pages/OverviewPage'
import { ProfilePage } from './pages/ProfilePage'
import { ProfitPage } from './pages/ProfitPage'
import { ReportsPage } from './pages/ReportsPage'
import { ResultsPage } from './pages/ResultsPage'
import { SettingsPage } from './pages/SettingsPage'
import { UploadPage } from './pages/UploadPage'
import { navigate, useRoute } from './router'
import type { Route } from './router'
import { ToastProvider } from './toast'
import { WorkspaceProvider } from './workspace'

function Page({ route }: { route: Route }) {
  switch (route.name) {
    case 'upload':
      return <UploadPage onUploaded={(id) => navigate({ name: 'doc', id })} />
    case 'authenticity':
      return <AuthenticityPage />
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
      return <ResultsPage key={route.id} docId={route.id} />
    default:
      return <OverviewPage />
  }
}

export default function App() {
  const route = useRoute()
  return (
    <ToastProvider>
      <WorkspaceProvider>
        <BatchProvider>
          <Shell route={route}>
            <Page route={route} />
          </Shell>
        </BatchProvider>
      </WorkspaceProvider>
    </ToastProvider>
  )
}
