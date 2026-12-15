import { Shell } from './components/Shell'
import { LibraryPage } from './pages/LibraryPage'
import { LogsPage } from './pages/LogsPage'
import { OverviewPage } from './pages/OverviewPage'
import { ReportsPage } from './pages/ReportsPage'
import { ResultsPage } from './pages/ResultsPage'
import { ReviewQueuePage } from './pages/ReviewQueuePage'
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
    case 'library':
      return <LibraryPage />
    case 'review':
      return <ReviewQueuePage />
    case 'logs':
      return <LogsPage />
    case 'reports':
      return <ReportsPage />
    case 'settings':
      return <SettingsPage />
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
        <Shell route={route}>
          <Page route={route} />
        </Shell>
      </WorkspaceProvider>
    </ToastProvider>
  )
}
