import Markdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'

// The one place in the app that interprets the model's markup: LaTeX between dollars, **bold**,
// `code`, and lists. react-markdown does not render raw HTML unless rehype-raw is added — which is
// exactly why it is safe to point at a model's reply, so never add it. KaTeX draws a broken formula
// in red where it stands instead of throwing, so one malformed expression cannot take a page down.
const REMARK = [remarkMath]
const REHYPE = [[rehypeKatex, { throwOnError: false, errorColor: 'var(--bad)' }]]

// A stray "#" must not open a heading level in the document outline: the screen owns the headings.
const BLOCK = { h1: 'p', h2: 'p', h3: 'p', h4: 'p', h5: 'p', h6: 'p' }
// Inline use — a title, a quiz option, a key point — where a wrapping <p> would break the layout.
const INLINE = { ...BLOCK, p: ({ children }) => <>{children}</> }

export default function FormattedText({ children, inline = false }) {
  if (children === null || children === undefined || children === '') return null
  return (
    <Markdown remarkPlugins={REMARK} rehypePlugins={REHYPE} components={inline ? INLINE : BLOCK}>
      {String(children)}
    </Markdown>
  )
}
