import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { deletePlan } from '../api.js'
import { useAppState } from '../state.jsx'

export default function SettingsPanel({ onClose }) {
  const { state, refresh } = useAppState()
  const [confirming, setConfirming] = useState(false)
  const navigate = useNavigate()
  const config = state?.config

  async function reset() {
    await deletePlan()
    await refresh()
    onClose()
    navigate('/new')
  }

  return (
    <div className="overlay" onClick={onClose}>
      <aside className="panel" onClick={(e) => e.stopPropagation()}>
        <h2>Impostazioni</h2>
        <dl>
          <dt>Modello</dt><dd>{config?.model}</dd>
          <dt>Backend</dt><dd>{config?.backend}</dd>
          <dt>Lingua</dt><dd>{config?.language}</dd>
          <dt>Ricerca web</dt><dd>{config?.search_enabled ? 'attiva' : 'disattivata'}</dd>
        </dl>
        <p className="muted">Si cambiano in demo/config.json.</p>
        {confirming ? (
          <div className="row">
            <button className="danger" onClick={reset}>Sì, cancella tutto</button>
            <button onClick={() => setConfirming(false)}>Annulla</button>
          </div>
        ) : (
          <button className="danger" onClick={() => setConfirming(true)}>Cancella il piano</button>
        )}
        <button className="link close" onClick={onClose}>Chiudi</button>
      </aside>
    </div>
  )
}
