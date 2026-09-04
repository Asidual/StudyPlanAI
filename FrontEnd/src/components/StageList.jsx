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
  // The researcher stages (01_queries, 02_sources) never appear when web search is off, and
  // 06_repair never appears when the reviewer found nothing to fix — a missing artifact only
  // means "pending" if nothing later has already landed; otherwise it was skipped.
  let lastPresent = -1
  STAGES.forEach(([name], i) => { if (artifacts.includes(name)) lastPresent = i })

  return (
    <ol className="stages">
      {STAGES.map(([name, label], i) => {
        const present = artifacts.includes(name)
        let status
        if (present) status = 'done'
        else if (i < lastPresent) status = 'skipped'
        else if (i === lastPresent + 1) status = 'active'
        else status = 'todo'
        return (
          <li key={name} className={status}>
            {status === 'skipped' ? `${label} — saltata` : label}
          </li>
        )
      })}
    </ol>
  )
}
