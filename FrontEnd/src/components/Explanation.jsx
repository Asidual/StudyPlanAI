import FormattedText from './FormattedText.jsx'

export default function Explanation({ text, keyPoints }) {
  return (
    <div className="lesson-body">
      <article className="reading">
        <FormattedText>{text}</FormattedText>
      </article>
      {keyPoints?.length > 0 && (
        <aside className="keypoints">
          <h3>Punti chiave</h3>
          <ul>
            {keyPoints.map((k, i) => <li key={i}><FormattedText inline>{k}</FormattedText></li>)}
          </ul>
        </aside>
      )}
    </div>
  )
}
