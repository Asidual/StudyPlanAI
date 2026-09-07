// The only module that talks to the server. Every call returns parsed JSON or throws ApiError.

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(`/api${path}`, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
  } catch {
    throw new ApiError(0, 'Il server non risponde. È in esecuzione python demo.py web?')
  }
  if (response.status === 204) return null
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new ApiError(response.status, body.error || `Errore ${response.status}`)
  return body
}

const post = (path, body) =>
  request(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const getState = () => request('/state')
export const getPlan = () => request('/plan')
export const deletePlan = () => request('/plan', { method: 'DELETE' })
export const createPlan = (body) => post('/plan', body)
export const resumePlan = () => post('/plan/resume')
export const getLesson = (day) => request(`/lesson/${day}`)
export const generateLesson = (day) => post(`/lesson/${day}`)
export const generateExercises = (day) => post(`/lesson/${day}/exercises`)
export const submitQuiz = (day, answers) => post(`/lesson/${day}/quiz`, { answers })
export const completeDay = (day) => post(`/day/${day}/complete`)
export const getJob = (id) => request(`/jobs/${id}`)

// Follow a job's events. Returns a function that stops listening.
export function subscribeJob(id, from, { onEvent, onEnd }) {
  const source = new EventSource(`/api/jobs/${id}/events?from=${from}`)
  source.onmessage = (message) => {
    const event = JSON.parse(message.data)
    onEvent(event)
    if (event.type === 'done' || event.type === 'error') {
      source.close()
      onEnd(event)
    }
  }
  source.onerror = () => {
    // A transport failure (dev-server restart, network blip), not a server-reported job outcome.
    // In the normal case a terminal `done` or `error` event arrives first and closes the source via
    // onmessage above, so this never fires; when it does, the caller must not be left hanging.
    // Tagged distinctly from the server's own `error` events so a caller can retry the connection
    // instead of treating a dropped stream as a failed job.
    source.close()
    onEnd({ type: 'transport-error', text: 'Connessione al server interrotta.' })
  }
  return () => source.close()
}
