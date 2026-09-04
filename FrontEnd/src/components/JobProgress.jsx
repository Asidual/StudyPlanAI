import { useEffect, useState } from 'react'
import { getJob, subscribeJob } from '../api.js'
import StageList from './StageList.jsx'

const MAX_RECONNECT_ATTEMPTS = 3
const RECONNECT_DELAY_MS = 2000

// onDone receives the job snapshot from GET /api/jobs/{id} — id, kind, state, error, artifacts,
// events. There is no `result` field on the wire; a caller that needs the finished plan or lesson
// must fetch it separately (e.g. via getPlan or getLesson) once onDone fires.
export default function JobProgress({ jobId, kind, onDone, onError }) {
  const [events, setEvents] = useState([])
  const [artifacts, setArtifacts] = useState([])

  useEffect(() => {
    // One mutable record for this effect run's whole lifecycle. Every callback reads and writes
    // through it, and cleanup tears down exactly what it currently holds — never a `stop` that was
    // still the initial no-op when the effect body returned. That matters under StrictMode's
    // dev-only double mount: the first mount's cleanup runs before its `getJob` resolves, so
    // `cancelled` is already true by the time that response arrives and the callback below bails
    // before ever subscribing — nothing is created for the first mount, so nothing leaks.
    const ctrl = {
      cancelled: false,
      unsubscribe: () => {},
      poll: null,
      retryTimer: null,
      attemptsLeft: MAX_RECONNECT_ATTEMPTS,
    }

    function follow(from) {
      ctrl.unsubscribe = subscribeJob(jobId, from, {
        onEvent: (event) => {
          if (!ctrl.cancelled) setEvents((list) => [...list, event])
        },
        onEnd: (event) => {
          if (ctrl.cancelled) return
          if (event.type === 'done') {
            clearInterval(ctrl.poll)
            getJob(jobId).then(onDone).catch(() => onDone(null))
            return
          }
          if (event.type !== 'transport-error') {
            // A genuine server-reported build failure, not a dropped connection.
            clearInterval(ctrl.poll)
            onError(event.text)
            return
          }
          // The stream dropped, but the job is likely still running: reconnect instead of
          // reporting the build as dead. Bounded — a handful of attempts, not an endless loop.
          if (ctrl.attemptsLeft <= 0) {
            clearInterval(ctrl.poll)
            onError(event.text)
            return
          }
          ctrl.attemptsLeft -= 1
          ctrl.retryTimer = setTimeout(() => {
            if (ctrl.cancelled) return
            getJob(jobId).then((job) => {
              if (ctrl.cancelled) return
              setEvents(job.events)
              setArtifacts(job.artifacts)
              if (job.state === 'running') {
                follow(job.events.length)
              } else {
                clearInterval(ctrl.poll)
                if (job.state === 'done') onDone(job)
                else onError(job.error)
              }
            }).catch(() => {
              if (ctrl.cancelled) return
              clearInterval(ctrl.poll)
              onError('Connessione al server persa. Riprova.')
            })
          }, RECONNECT_DELAY_MS)
        },
      })
    }

    getJob(jobId).then((job) => {
      if (ctrl.cancelled) return
      setEvents(job.events)
      setArtifacts(job.artifacts)
      if (job.state !== 'running') {
        return job.state === 'done' ? onDone(job) : onError(job.error)
      }
      ctrl.poll = setInterval(() => {
        getJob(jobId).then((j) => { if (!ctrl.cancelled) setArtifacts(j.artifacts) }).catch(() => {})
      }, 3000)
      follow(job.events.length)
    }, (err) => {
      if (!ctrl.cancelled) onError(err.message)
    })

    return () => {
      ctrl.cancelled = true
      ctrl.unsubscribe()
      clearInterval(ctrl.poll)
      clearTimeout(ctrl.retryTimer)
    }
  }, [jobId])

  return (
    <section className="progressview">
      {kind === 'plan' && <StageList artifacts={artifacts} />}
      <ul className="log">
        {events.filter((e) => e.text).map((e) => (
          <li key={e.i} className={e.type}>{e.text}</li>
        ))}
      </ul>
    </section>
  )
}
