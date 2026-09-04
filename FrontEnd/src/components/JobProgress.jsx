import { useEffect, useState } from 'react'
import { getJob, subscribeJob } from '../api.js'
import StageList from './StageList.jsx'

export default function JobProgress({ jobId, kind, onDone, onError }) {
  const [events, setEvents] = useState([])
  const [artifacts, setArtifacts] = useState([])

  useEffect(() => {
    let stop = () => {}
    let poll
    let cancelled = false
    getJob(jobId).then((job) => {
      if (cancelled) return
      setEvents(job.events)
      setArtifacts(job.artifacts)
      if (job.state !== 'running') {
        return job.state === 'done' ? onDone(job) : onError(job.error)
      }
      poll = setInterval(() => {
        getJob(jobId).then((j) => setArtifacts(j.artifacts)).catch(() => {})
      }, 3000)
      stop = subscribeJob(jobId, job.events.length, {
        onEvent: (event) => setEvents((list) => [...list, event]),
        onEnd: (event) => {
          clearInterval(poll)
          if (event.type === 'done') getJob(jobId).then(onDone).catch(() => onDone(null))
          else onError(event.text)
        },
      })
    }, (err) => {
      if (!cancelled) onError(err.message)
    })
    return () => { cancelled = true; stop(); clearInterval(poll) }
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
