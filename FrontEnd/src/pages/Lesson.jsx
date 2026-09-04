import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { completeDay, generateLesson, getLesson, submitQuiz } from '../api.js'
import { useAppState } from '../state.jsx'
import Explanation from '../components/Explanation.jsx'
import Exercise from '../components/Exercise.jsx'
import JobProgress from '../components/JobProgress.jsx'
import Quiz from '../components/Quiz.jsx'

const STEPS = ['Spiegazione', 'Esercizi', 'Quiz']

export default function Lesson() {
  const day = Number(useParams().day)
  const { refresh } = useAppState()
  const navigate = useNavigate()
  const [lesson, setLesson] = useState(null)
  const [jobId, setJobId] = useState(null)
  const [error, setError] = useState(null)
  const [step, setStep] = useState(0)

  // `isCurrent` guards every state update and every further request against a stale run: in
  // development React.StrictMode mounts this effect twice, and without the guard the first run's
  // POST /api/lesson/{day} would still be in flight when the second starts, racing it into a 409
  // that overwrites the real job progress with an error.
  async function load(isCurrent = () => true) {
    try {
      const l = await getLesson(day)
      if (isCurrent()) setLesson(l)
      return
    } catch (e) {
      if (e.status !== 404) { if (isCurrent()) setError(e.message); return }
    }
    if (!isCurrent()) return
    try {
      const started = await generateLesson(day)
      if (!isCurrent()) return
      if (started?.job_id) setJobId(started.job_id)
      else setLesson(await getLesson(day))
    } catch (e2) {
      if (isCurrent()) setError(e2.message)
    }
  }

  useEffect(() => {
    let cancelled = false
    setLesson(null); setStep(0); setError(null); setJobId(null)
    load(() => !cancelled)
    return () => { cancelled = true }
  }, [day])

  if (error) return <p className="error">{error}</p>
  if (jobId) {
    return (
      <JobProgress
        jobId={jobId} kind="lesson"
        onDone={() => { setJobId(null); load() }}
        onError={(message) => { setJobId(null); setError(message) }}
      />
    )
  }
  if (!lesson) return <p className="muted">Preparo la lezione…</p>

  const answered = lesson.answered

  return (
    <article>
      <p className="muted">Giorno {day}</p>
      <h1>{lesson.title}</h1>
      <nav className="stepper">
        {STEPS.map((label, i) => (
          <button key={label} className={i === step ? 'step active' : 'step'} onClick={() => setStep(i)}>
            {label}
          </button>
        ))}
      </nav>

      {step === 0 && <Explanation text={lesson.explanation} keyPoints={lesson.key_points} />}
      {step === 1 && lesson.exercises.map((ex, i) => <Exercise key={i} index={i} exercise={ex} />)}
      {step === 2 && (
        <>
          <Quiz
            questions={lesson.quiz}
            initialAnswers={answered ? lesson.answers : null}
            initialResult={answered ? lesson.result : null}
            onSubmit={(answers) => submitQuiz(day, answers)}
          />
          <button
            className="primary complete"
            onClick={async () => { await completeDay(day); await refresh(); navigate('/') }}
          >
            Segna come completato
          </button>
        </>
      )}

      <div className="row">
        <button disabled={step === 0} onClick={() => setStep(step - 1)}>Indietro</button>
        <button disabled={step === STEPS.length - 1} onClick={() => setStep(step + 1)}>Avanti</button>
      </div>
    </article>
  )
}
