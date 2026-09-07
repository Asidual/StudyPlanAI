import { useState } from 'react'
import FormattedText from './FormattedText.jsx'

export default function Exercise({ index, exercise }) {
  const [shown, setShown] = useState(false)
  return (
    <div className="exercise">
      <h3>Esercizio {index + 1}</h3>
      <div className="reading"><FormattedText>{exercise.question}</FormattedText></div>
      {shown
        ? <div className="solution reading"><FormattedText>{exercise.solution}</FormattedText></div>
        : <button onClick={() => setShown(true)}>Mostra la soluzione</button>}
    </div>
  )
}
