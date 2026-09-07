import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { completeDay, generateExercises, generateLesson, getLesson, getPlan, getState, submitQuiz } from '../api.js'
import { useAppState } from '../state.jsx'
import { friendlyError } from '../errors.js'
import Explanation from '../components/Explanation.jsx'
import Exercise from '../components/Exercise.jsx'
import FormattedText from '../components/FormattedText.jsx'
import JobProgress from '../components/JobProgress.jsx'
import Quiz from '../components/Quiz.jsx'

const STEPS = ['Spiegazione', 'Esercizi', 'Quiz']

// validate_lesson only runs on newly generated lessons; a lesson saved before it landed is
// served as-is by public_lesson, so it can still plainly be missing a key. The CLI already
// defends with lesson.get(key, default); this is the browser's equivalent for those older
// files, so a thin lesson degrades instead of white-screening.
function normalizeLesson(l) {
  return {
    ...l,
    explanation: l.explanation || '',
    key_points: l.key_points || [],
    exercises: l.exercises || [],
    extra_exercises: l.extra_exercises || [],
    quiz: l.quiz || [],
  }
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
  // The just-submitted quiz attempt for this day, kept alive here (not inside Quiz) so stepping
  // away to re-read the explanation and back to the quiz still shows it corrected and locked,
  // even though `lesson.answered` only catches up once `load()` re-fetches from the server.
  const [quizAttempt, setQuizAttempt] = useState(null) // { answers, result }
  // A second, smaller job than the lesson's own: it must not replace the whole page with a
  // progress view, only the area under the exercises.
  const [exerciseJob, setExerciseJob] = useState(null)
  const [exerciseError, setExerciseError] = useState(null)
  // Same problem Quiz.jsx solves with its own sendingRef: `useState` is batched, so two clicks on
  // "Genera altri esercizi" in the same tick both see `exerciseJob` as null before either
  // re-render lands. This ref updates synchronously and is what actually stops the second POST.
  const exerciseSendingRef = useRef(false)

  // Tracks the day actually on screen so callbacks created for an earlier day (see onDone/onError
  // below) can tell they are stale once the user has navigated on, instead of writing their result
  // into the current render's state.
  const dayRef = useRef(day)
  dayRef.current = day

  // `isCurrent` guards every state update and every further request against a stale run: in
  // development React.StrictMode mounts this effect twice, and without the guard the first run's
  // POST /api/lesson/{day} would still be in flight when the second starts, racing it into a 409
  // that overwrites the real job progress with an error.
  //
  // Every success path also clears `error`: leaving day D while its generation is running and
  // coming back re-enters here, gets a 409 (the same job is still running) and sets `error` -
  // and when that original job's own onDone later arrives (guarded above to still apply, since
  // the user is back on D) and loads the finished lesson, a stale error must not keep hiding it.
  async function load(isCurrent = () => true) {
    try {
      const l = await getLesson(day)
      if (isCurrent()) { setLesson(normalizeLesson(l)); setError(null) }
      return
    } catch (e) {
      if (e.status !== 404) { if (isCurrent()) setError(friendlyError(e)); return }
    }
    if (!isCurrent()) return
    try {
      const started = await generateLesson(day)
      if (!isCurrent()) return
      if (started?.job_id) { setJob({ id: started.job_id, day }); setError(null) }
      else { setLesson(normalizeLesson(await getLesson(day))); setError(null) }
    } catch (e2) {
      if (!isCurrent()) return
      if (e2.status === 409) {
        // The generation this 409 refers to is very likely the one this same user just started
        // for this same day (only one job runs at a time). Rather than dead-ending on a message,
        // reattach to it so the page keeps watching and lands on the lesson when it finishes.
        try {
          const state = await getState()
          if (!isCurrent()) return
          const running = state.running_job
          if (running?.kind === 'lesson') { setJob({ id: running.id, day }); setError(null); return }
          if (running?.kind === 'plan') {
            setError('È in corso la creazione di un nuovo piano di studio. Riprova tra qualche minuto.')
            return
          }
        } catch {
          // getState itself failed: fall through to the generic message below.
        }
      }
      setError(friendlyError(e2))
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
    setLesson(null); setStep(0); setError(null); setJob(null); setPlan(null); setQuizAttempt(null)
    setExerciseJob(null); setExerciseError(null)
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
          setJob(null)
          // `load()` itself now awaits a network round trip (getLesson), so the check above only
          // proves the user was on forDay at the moment onDone fired - not throughout. Bind the
          // same day check as `isCurrent` so a resolution arriving after a further navigation is
          // discarded instead of overwriting whatever day is on screen by then.
          load(() => dayRef.current === forDay)
        }}
        onError={(message) => {
          if (dayRef.current !== forDay) return
          setJob(null); setError(message)
        }}
      />
    )
  }
  if (!lesson) return <p className="muted">Preparo la lezione…</p>

  const answered = lesson.answered || Boolean(quizAttempt)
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

  // Submitting grades on the server and records progress there; `quizAttempt` only mirrors that
  // result locally so re-visiting step 2 after stepping away keeps it corrected and locked
  // without waiting on a re-fetch of the lesson.
  async function handleQuizSubmit(answers) {
    const result = await submitQuiz(day, answers)
    setQuizAttempt({ answers, result })
    return result
  }

  async function moreExercises() {
    if (exerciseSendingRef.current) return
    exerciseSendingRef.current = true
    setExerciseError(null)
    try {
      const started = await generateExercises(day)
      if (started?.job_id) setExerciseJob({ id: started.job_id, day })
    } catch (e) {
      setExerciseError(friendlyError(e))
    } finally {
      exerciseSendingRef.current = false
    }
  }

  const allExercises = [...lesson.exercises, ...lesson.extra_exercises]
  // Pinned once at render time, like the lesson's own `forDay` above: a resolution arriving after
  // the user has navigated to another day must not touch that day's state.
  const exerciseForDay = exerciseJob?.day

  return (
    <article>
      <p className="muted">Giorno {day}</p>
      <h1><FormattedText inline>{lesson.title}</FormattedText></h1>
      <nav className="stepper">
        {STEPS.map((label, i) => (
          <button key={label} className={i === step ? 'step active' : 'step'} onClick={() => setStep(i)}>
            {label}
          </button>
        ))}
      </nav>

      {step === 0 && (
        <Explanation text={lesson.explanation} keyPoints={lesson.key_points} />
      )}
      {step === 1 && (
        <section className="exercises">
          {allExercises.map((ex, i) => <Exercise key={i} index={i} exercise={ex} />)}
          {exerciseJob ? (
            <JobProgress
              key={exerciseJob.id}
              jobId={exerciseJob.id}
              kind="exercises"
              onDone={() => {
                if (dayRef.current !== exerciseForDay) return // user moved on while the job was finishing
                setExerciseJob(null)
                setExerciseError(null)
                // Re-read from the server rather than splicing the reply into state: what is on
                // screen then is what is on disk. Same day guard as the lesson's own job.
                load(() => dayRef.current === exerciseForDay)
              }}
              onError={(message) => {
                if (dayRef.current !== exerciseForDay) return
                setExerciseJob(null); setExerciseError(message)
              }}
            />
          ) : !lesson.exercises_full && (
            <button className="primary" onClick={moreExercises}>Genera altri esercizi</button>
          )}
          {exerciseError && <p className="error">{exerciseError}</p>}
        </section>
      )}
      {step === 2 && (
        <>
          <Quiz
            questions={lesson.quiz}
            initialAnswers={quizAttempt ? quizAttempt.answers : (answered ? lesson.answers : null)}
            initialResult={quizAttempt ? quizAttempt.result : (answered ? lesson.result : null)}
            onSubmit={handleQuizSubmit}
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
