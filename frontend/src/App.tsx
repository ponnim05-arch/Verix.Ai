import { useState } from 'react'
import { ResultsPage } from './pages/ResultsPage'
import { UploadPage } from './pages/UploadPage'

export default function App() {
  const [docId, setDocId] = useState<string | null>(null)
  return (
    <>
      <header className="topbar">
        <span className="logo">VERIX</span>
        <span className="tagline">Self-healing document verification</span>
      </header>
      <main>
        {docId ? <ResultsPage docId={docId} onBack={() => setDocId(null)} /> : <UploadPage onUploaded={setDocId} />}
      </main>
    </>
  )
}
