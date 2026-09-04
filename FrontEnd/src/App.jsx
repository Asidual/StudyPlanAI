import { useState } from 'react'
import { Link, Route, Routes } from 'react-router-dom'
import SettingsPanel from './components/SettingsPanel.jsx'
import Today from './pages/Today.jsx'
import NewPlan from './pages/NewPlan.jsx'
import Lesson from './pages/Lesson.jsx'
import Plan from './pages/Plan.jsx'
import { useAppState } from './state.jsx'

export default function App() {
  const { offline } = useAppState()
  const [settingsOpen, setSettingsOpen] = useState(false)

  return (
    <>
      {offline && <div className="banner">Server non raggiungibile. Riprovo…</div>}
      <header className="topbar">
        <Link to="/" className="brand">StudyPlanAI</Link>
        <nav>
          <Link to="/">Oggi</Link>
          <Link to="/plan">Piano</Link>
          <button className="link" onClick={() => setSettingsOpen(true)}>Impostazioni</button>
        </nav>
      </header>
      {settingsOpen && <SettingsPanel onClose={() => setSettingsOpen(false)} />}
      <main>
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/new" element={<NewPlan />} />
          <Route path="/plan" element={<Plan />} />
          <Route path="/day/:day" element={<Lesson />} />
        </Routes>
      </main>
    </>
  )
}
