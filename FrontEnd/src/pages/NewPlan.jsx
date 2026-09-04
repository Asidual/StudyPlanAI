import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { createPlan, resumePlan } from '../api.js'
import { useAppState } from '../state.jsx'
import { friendlyError } from '../errors.js'
import JobProgress from '../components/JobProgress.jsx'

const LEVELS = [['beginner', 'principiante'], ['intermediate', 'intermedio'], ['advanced', 'avanzato']]

export default function NewPlan() {
  const { state, refresh } = useAppState()
  const navigate = useNavigate()
  const [jobId, setJobId] = useState(state?.running_job?.kind === 'plan' ? state.running_job.id : null)
  const [error, setError] = useState(null)
  const [skipResume, setSkipResume] = useState(false)
  const [form, setForm] = useState({ topic: '', total_days: 10, minutes_per_day: 60, level: 'beginner' })

  if (!state) return null
  const config = state.config

  const start = (promise) => promise.then((r) => { setError(null); setJobId(r.job_id) })
                                    .catch((e) => setError(friendlyError(e)))

  if (jobId) {
    return (
      <>
        {error && <p className="error">{error}</p>}
        <JobProgress
          key={jobId}
          jobId={jobId}
          kind="plan"
          onDone={async () => { await refresh(); navigate('/') }}
          onError={(message) => {
            // The build stopped, but its artifacts are still on disk and resumable — refresh so
            // `state.interrupted_build` picks it up and the resume card (which already renders
            // `error` and offers Riprendi) takes over instead of an empty new-plan form.
            setError(message)
            setJobId(null)
            setSkipResume(false)
            refresh()
          }}
        />
      </>
    )
  }

  if (state.interrupted_build && !skipResume) {
    const b = state.interrupted_build
    return (
      <section className="card">
        <h1>C'è una generazione interrotta</h1>
        <p>«{b.topic}» — {b.total_days} giorni × {b.minutes_per_day} min, livello {b.level}.</p>
        {error && <p className="error">{error}</p>}
        <div className="row">
          <button className="primary" onClick={() => start(resumePlan())}>Riprendi</button>
          <button onClick={() => setSkipResume(true)}>Ricomincia da capo</button>
        </div>
      </section>
    )
  }

  function submit(e) {
    e.preventDefault()
    // Trim before validating: the server strips the topic before checking its length, so a value
    // that is only whitespace-padded to 3 characters must not slip past the client-side check.
    const topic = form.topic.trim()
    if (topic.length <= 2) {
      setError('Il titolo deve avere più di 2 caratteri.')
      return
    }
    start(createPlan({
      topic,
      total_days: Number(form.total_days),
      minutes_per_day: Number(form.minutes_per_day),
      level: form.level,
    }))
  }

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value })

  return (
    <form className="card stack" onSubmit={submit}>
      <h1>Nuovo piano di studio</h1>
      {error && <p className="error">{error}</p>}
      <label>Cosa vuoi studiare
        <input value={form.topic} onChange={set('topic')} minLength={3} required autoFocus />
      </label>
      <label>Per quanti giorni
        <input type="number" min="1" max="60" value={form.total_days} onChange={set('total_days')} />
      </label>
      <label>Minuti al giorno
        <input type="number" min="10" max="480" value={form.minutes_per_day} onChange={set('minutes_per_day')} />
      </label>
      <label>Livello di partenza
        <select value={form.level} onChange={set('level')}>
          {LEVELS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <p className="muted">
        Modello: {config.model} · lingua {config.language} · ricerca web{' '}
        {config.search_enabled ? 'attiva' : 'disattivata'}. La generazione richiede alcuni minuti.
      </p>
      <button className="primary" type="submit">Genera il piano</button>
    </form>
  )
}
