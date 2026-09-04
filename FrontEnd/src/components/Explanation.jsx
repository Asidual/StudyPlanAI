export default function Explanation({ text, keyPoints }) {
  const paragraphs = (text || '').split(/\n\s*\n/).filter((p) => p.trim())
  return (
    <div className="lesson-body">
      <article className="reading">
        {paragraphs.map((p, i) => <p key={i}>{p}</p>)}
      </article>
      {keyPoints?.length > 0 && (
        <aside className="keypoints">
          <h3>Punti chiave</h3>
          <ul>{keyPoints.map((k, i) => <li key={i}>{k}</li>)}</ul>
        </aside>
      )}
    </div>
  )
}
