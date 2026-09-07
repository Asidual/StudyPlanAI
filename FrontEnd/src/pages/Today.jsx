import { useEffect, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { getPlan } from '../api.js'
import { useAppState } from '../state.jsx'
import { friendlyError } from '../errors.js'
import ProgressBar from '../components/ProgressBar.jsx'
import FormattedText from '../components/FormattedText.jsx'

export default function Today() {
  const { state } = useAppState()
  const [plan, setPlan] = useState(null)
  const [error, setError] = useState(null)
  const [gone, setGone] = useState(false)

  useEffect(() => {
    if (!state?.has_plan) return
    getPlan()
      .then((data) => {
        setPlan(data)
        setError(null)
      })
      .catch((err) => {
        setPlan(null)
        if (err.status === 404) {
          setGone(true)
        } else {
          setError(friendlyError(err))
        }
      })
  }, [state?.has_plan])

  if (!state) return null
  if (!state.has_plan) return <Navigate to="/new" replace />
  // The plan can disappear under us (deleted from another tab) between /api/state reporting
  // has_plan and this fetch landing — go to /new ourselves rather than waiting on a re-render
  // we don't control.
  if (gone) return <Navigate to="/new" replace />
  if (error) return <p className="error">{error}</p>
  if (!plan) return <p className="muted">Carico il piano…</p>

  const day = plan.current_day
  if (day > plan.total_days) {
    return (
      <section className="card">
        <h1>Piano completato</h1>
        <p>Hai finito «{plan.topic}» in {plan.total_days} giorni.</p>
        <Link className="btn" to="/new">Inizia un nuovo argomento</Link>
      </section>
    )
  }

  const info = plan.days[day - 1]
  return (
    <>
      <section className="card">
        <p className="muted">Giorno {day} di {plan.total_days} — {plan.topic}</p>
        <h1><FormattedText inline>{info.title}</FormattedText></h1>
        <p><FormattedText inline>{info.goal}</FormattedText></p>
        <p className="muted">{plan.minutes_per_day} minuti</p>
        <Link className="btn primary" to={`/day/${day}`}>Inizia</Link>
      </section>
      <ProgressBar value={day - 1} max={plan.total_days} />
      {state.plan_summary?.streak > 0 && (
        <p className="muted">Sei di fila da {state.plan_summary.streak} giorni.</p>
      )}
    </>
  )
}
