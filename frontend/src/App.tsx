import { useState } from 'react'
import { ResultsPage } from './pages/ResultsPage'
import { SettingsPage } from './pages/SettingsPage'
import { UploadPage } from './pages/UploadPage'

export default function App() {
  const [docId, setDocId] = useState<string | null>(null)
  const [showSettings, setShowSettings] = useState(false)
  const open = (settings: boolean) => {
    setShowSettings(settings)
    if (settings) setDocId(null)
  }
  return (
    <>
      <header className="topbar">
        <span className="logo">VERIX</span>
        <span className="tagline">Self-healing document verification</span>
        <nav className="nav">
          <button type="button" className={showSettings ? '' : 'active'} onClick={() => open(false)}>Verify</button>
          <button type="button" className={showSettings ? 'active' : ''} onClick={() => open(true)}>Settings</button>
        </nav>
      </header>
      <main>
        {showSettings ? (
          <SettingsPage />
        ) : docId ? (
          <ResultsPage docId={docId} onBack={() => setDocId(null)} />
        ) : (
          <UploadPage onUploaded={setDocId} />
        )}
      </main>
    </>
  )
}
