// The seven pipeline artifacts, in order, with the label shown to the user.
const STAGES = [
  ['00_inputs', 'Impostazioni'],
  ['01_queries', 'Ricerca web'],
  ['02_sources', 'Fonti'],
  ['03_curriculum', 'Programma'],
  ['04_schedule', 'Calendario'],
  ['05_review', 'Revisione'],
  ['06_repair', 'Correzioni'],
]

export default function StageList({ artifacts }) {
  const firstTodo = STAGES.findIndex(([name]) => !artifacts.includes(name))
  return (
    <ol className="stages">
      {STAGES.map(([name, label], i) => {
        const status = artifacts.includes(name) ? 'done' : i === firstTodo ? 'active' : 'todo'
        return <li key={name} className={status}>{label}</li>
      })}
    </ol>
  )
}
