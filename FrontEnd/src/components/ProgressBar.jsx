export default function ProgressBar({ value, max }) {
  const pct = max > 0 ? Math.round((value / max) * 100) : 0
  return (
    <div
      className="progress"
      role="progressbar"
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-label={`${value} / ${max} giorni`}
    >
      <div className="progress-fill" style={{ width: `${pct}%` }} />
      <span className="progress-label">{value} / {max} giorni</span>
    </div>
  )
}
