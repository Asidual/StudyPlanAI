import { useState } from 'react'

export default function Quiz({ questions, initialAnswers, initialResult, onSubmit }) {
  const [answers, setAnswers] = useState(initialAnswers || questions.map(() => null))
  const [result, setResult] = useState(initialResult || null)
  const [sending, setSending] = useState(false)

  async function send() {
    setSending(true)
    try {
      setResult(await onSubmit(answers))
    } finally {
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
        <button className="primary" onClick={send} disabled={sending}>
          {sending ? 'Correggo…' : 'Correggi'}
        </button>
      )}
    </div>
  )
}
