import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { completeDay, generateLesson, getLesson, getPlan, submitQuiz } from '../api.js'
import { useAppState } from '../state.jsx'
import Explanation from '../components/Explanation.jsx'
import Exercise from '../components/Exercise.jsx'
import JobProgress from '../components/JobProgress.jsx'
import Quiz from '../components/Quiz.jsx'

const STEPS = ['Spiegazione', 'Esercizi', 'Quiz']

// The model's JSON reply is never validated for shape (only parsed), so a lesson can plainly be
// missing a key. The CLI already defends with lesson.get(key, default); this is the browser's
// equivalent so a thin lesson degrades instead of white-screening.
function normalizeLesson(l) {
  return {
    ...l,
    explanation: l.explanation || '',
    key_points: l.key_points || [],
    exercises: l.exercises || [],
    quiz: l.quiz || [],
  }
}

// Maps a server ApiError to a message an Italian reader can act on. Status 0 (fetch itself
// failed) already carries an Italian message from api.js, so it passes through unchanged.
function friendlyError(e) {
  if (e.status === 0) return e.message
  if (e.status === 409) return "C'è già una generazione in corso."
  if (e.status === 400) return 'Giorno non valido per questo piano.'
  return 'Si è verificato un errore imprevisto. Riprova.'
}

export default function Lesson() {
  const day = Number(useParams().day)
  const { refresh } = useAppState()
  const navigate = useNavigate()
  const [lesson, setLesson] = useState(null)
  const [plan, setPlan] = useState(null)
  const [job, setJob] = useState(null) // { id, day } - the day this job was started for
  const [error, setError] = useState(null)
  const [step, setStep] = useState(0)

  // Tracks the day actually on screen so callbacks created for an earlier day (see onDone/onError
  // below) can tell they are stale once the user has navigated on, instead of writing their result
  // into the current render's state.
  const dayRef = useRef(day)
  dayRef.current = day

  // `isCurrent` guards every state update and every further request against a stale run: in
  // development React.StrictMode mounts this effect twice, and without the guard the first run's
  // POST /api/lesson/{day} would still be in flight when the second starts, racing it into a 409
  // that overwrites the real job progress with an error.
  async function load(isCurrent = () => true) {
    try {
      const l = await getLesson(day)
      if (isCurrent()) setLesson(normalizeLesson(l))
      return
    } catch (e) {
      if (e.status !== 404) { if (isCurrent()) setError(friendlyError(e)); return }
    }
    if (!isCurrent()) return
    try {
      const started = await generateLesson(day)
      if (!isCurrent()) return
      if (started?.job_id) setJob({ id: started.job_id, day })
      else setLesson(normalizeLesson(await getLesson(day)))
    } catch (e2) {
      if (isCurrent()) setError(friendlyError(e2))
    }
  }

  // The plan carries `progress`, which says whether this day is already recorded as complete.
  // It is secondary information: if it fails to load, the complete control simply stays visible
  // rather than the whole page erroring over it.
  async function loadPlan(isCurrent) {
    try {
      const p = await getPlan()
      if (isCurrent()) setPlan(p)
    } catch {
      // ignore: see comment above
    }
  }

  useEffect(() => {
    let cancelled = false
    const isCurrent = () => !cancelled
    setLesson(null); setStep(0); setError(null); setJob(null); setPlan(null)
    load(isCurrent)
    loadPlan(isCurrent)
    return () => { cancelled = true }
  }, [day])

  if (error) return <p className="error">{error}</p>
  if (job) {
    const forDay = job.day
    return (
      <JobProgress
        jobId={job.id} kind="lesson"
        onDone={() => {
          if (dayRef.current !== forDay) return // user moved on while the job was finishing
          setJob(null); load()
        }}
        onError={(message) => {
          if (dayRef.current !== forDay) return
          setJob(null); setError(message)
        }}
      />
    )
  }
  if (!lesson) return <p className="muted">Preparo la lezione…</p>

  const answered = lesson.answered
  const alreadyCompleted = Boolean(plan?.progress?.[String(day)]?.completed_on)

  async function markComplete() {
    try {
      await completeDay(day)
      await refresh()
      navigate('/')
    } catch (e) {
      setError(friendlyError(e))
    }
  }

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
          {!alreadyCompleted && (
            <button className="primary complete" onClick={markComplete}>
              Segna come completato
            </button>
          )}
        </>
      )}

      <div className="row">
        <button disabled={step === 0} onClick={() => setStep(step - 1)}>Indietro</button>
        <button disabled={step === STEPS.length - 1} onClick={() => setStep(step + 1)}>Avanti</button>
      </div>
    </article>
  )
}
