import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getPlan } from '../api.js'
import { friendlyError } from '../errors.js'
import FormattedText from '../components/FormattedText.jsx'

export default function Plan() {
  const [plan, setPlan] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    getPlan()
      .then((data) => {
        setPlan(data)
        setError(null)
      })
      .catch((err) => {
        setPlan(null)
        // 404 means there simply is no plan yet — that's the empty state, not an error.
        setError(err.status === 404 ? null : friendlyError(err))
      })
      .finally(() => setLoading(false))
  }, [])

  if (loading) return <p className="muted">Carico il piano…</p>
  if (error) return <p className="error">{error}</p>
  if (!plan) return <p className="muted">Nessun piano.</p>

  const progress = plan.progress || {}
  return (
    <section>
      <h1>{plan.topic}</h1>
      <p className="muted">
        {plan.total_days} giorni × {plan.minutes_per_day} min — livello {plan.level}
      </p>
      {plan.summary && <div className="reading"><FormattedText>{plan.summary}</FormattedText></div>}
      <ol className="daylist">
        {plan.days.map((d) => {
          const done = Boolean(progress[String(d.day)]?.completed_on)
          const score = progress[String(d.day)]?.score
          const open = done || d.day <= plan.current_day
          const label = (
            <>
              <span className="mark">{done ? '✓' : d.day === plan.current_day ? '▸' : ''}</span>
              <span className="daynum">Giorno {d.day}</span>
              <span className="daytitle"><FormattedText inline>{d.title}</FormattedText></span>
              {d.kind === 'review' && <span className="tag">Ripasso</span>}
              {typeof score === 'number' && (
                <span className="score">{score}/{progress[String(d.day)].total}</span>
              )}
            </>
          )
          return (
            <li key={d.day} className={done ? 'done' : d.day === plan.current_day ? 'current' : ''}>
              {open ? <Link to={`/day/${d.day}`}>{label}</Link> : <span>{label}</span>}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
