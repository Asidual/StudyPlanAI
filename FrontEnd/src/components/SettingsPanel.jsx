import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { deletePlan } from '../api.js'
import { useAppState } from '../state.jsx'
import { friendlyError } from '../errors.js'

export default function SettingsPanel({ onClose }) {
  const { state, refresh } = useAppState()
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState(null)
  const navigate = useNavigate()
  const config = state?.config

  async function reset() {
    // The delete-styled button is the last place that should fail silently: a 409 (a build is
    // running - see DELETE /api/plan) is the case a real user hits, but any failure here must be
    // shown rather than left as an unhandled rejection with the panel just sitting there.
    try {
      await deletePlan()
      await refresh()
      onClose()
      navigate('/new')
    } catch (e) {
      setError(friendlyError(e))
    }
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
        {error && <p className="error">{error}</p>}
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
