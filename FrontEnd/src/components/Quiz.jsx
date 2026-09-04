import { useRef, useState } from 'react'

// Same status -> Italian-message mapping as Lesson.jsx. Kept local rather than shared to stay
// inside this fix round's file list.
function friendlyError(e) {
  if (e.status === 0) return e.message // already Italian, from api.js
  if (e.status === 409) return "C'è già una generazione in corso."
  if (e.status === 400) return 'Richiesta non valida per questo giorno.'
  return 'Si è verificato un errore imprevisto. Riprova.'
}

export default function Quiz({ questions, initialAnswers, initialResult, onSubmit }) {
  const [answers, setAnswers] = useState(initialAnswers || questions.map(() => null))
  const [result, setResult] = useState(initialResult || null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState(null)
  // `sending` state is batched, so two clicks dispatched in the same tick (a fast double click)
  // both read it as `false` before either re-render lands. This ref updates synchronously and is
  // what actually stops the second submission from reaching the server.
  const sendingRef = useRef(false)

  if (!questions?.length) {
    return <p className="muted">Nessun quiz per questo giorno.</p>
  }

  async function send() {
    if (sendingRef.current) return
    sendingRef.current = true
    setSending(true)
    setError(null)
    try {
      setResult(await onSubmit(answers))
    } catch (e) {
      setError(friendlyError(e))
    } finally {
      sendingRef.current = false
      setSending(false)
    }
  }

  function classFor(qi, oi) {
    if (!result) return answers[qi] === oi ? 'option chosen' : 'option'
    const correction = result.corrections[qi]
    if (oi === correction.correct) return 'option correct'
    if (oi === correction.chosen) return 'option wrong'
    return 'option'
  }

  return (
    <div className="quiz">
      {questions.map((q, qi) => (
        <fieldset key={qi}>
          <legend>{qi + 1}. {q.question}</legend>
          {q.options.map((option, oi) => (
            <label key={oi} className={classFor(qi, oi)}>
              <input
                type="radio"
                name={`q${qi}`}
                checked={answers[qi] === oi}
                disabled={Boolean(result)}
                onChange={() => setAnswers(answers.map((a, i) => (i === qi ? oi : a)))}
              />
              {option}
            </label>
          ))}
        </fieldset>
      ))}
      {result ? (
        <p className="score-line">Punteggio: {result.score} su {result.total}</p>
      ) : (
        <>
          <button className="primary" onClick={send} disabled={sending}>
            {sending ? 'Correggo…' : 'Correggi'}
          </button>
          {error && <p className="error">{error}</p>}
        </>
      )}
    </div>
  )
}
