import { useState } from 'react'

export default function Exercise({ index, exercise }) {
  const [shown, setShown] = useState(false)
  return (
    <div className="exercise">
      <h3>Esercizio {index + 1}</h3>
      <p className="reading">{exercise.question}</p>
      {shown
        ? <p className="solution reading">{exercise.solution}</p>
        : <button onClick={() => setShown(true)}>Mostra la soluzione</button>}
    </div>
  )
}
