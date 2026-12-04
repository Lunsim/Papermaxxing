import { Fragment, useMemo } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'

type Segment = { text: string; math: boolean; display: boolean; raw: string }

/** Explicit TeX delimiters from arXiv, plus conventional AI math delimiters.
 * Avoid treating pairs of currency prices as inline math. */
export function splitMath(text: string): Segment[] {
  const pattern = /\\\(([\s\S]+?)\\\)|\\\[([\s\S]+?)\\\]|(?<!\\)\$\$([\s\S]+?)\$\$|(?<![\\$])\$(?![\s$])([^\n$]+?)(?<![\s\\])\$(?![\d$])/g
  const parts: Segment[] = []
  let last = 0
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0
    if (index > last) parts.push({ text: text.slice(last, index), raw: text.slice(last, index), math: false, display: false })
    const tex = match[1] ?? match[2] ?? match[3] ?? match[4]
    parts.push({ text: tex, raw: match[0], math: true, display: match[2] !== undefined || match[3] !== undefined })
    last = index + match[0].length
  }
  if (last < text.length) parts.push({ text: text.slice(last), raw: text.slice(last), math: false, display: false })
  return parts
}

export function MathFormula({ tex, raw, display = false }: { tex: string; raw?: string; display?: boolean }) {
  const html = useMemo(() => {
    if (tex.length > 20000) return null
    try {
      return katex.renderToString(tex, {
        displayMode: display,
        output: 'htmlAndMathml',
        trust: false,
        throwOnError: true,
        strict: 'ignore',
        maxExpand: 1000,
        maxSize: 20,
        macros: {},
      })
    } catch {
      return null
    }
  }, [tex, display])
  if (html === null) {
    return <span className="break-words font-mono text-sm" title="Unsupported LaTeX; showing the source">{raw ?? tex}</span>
  }
  // Only KaTeX's own output, with untrusted commands disabled, is inserted.
  return (
    <span
      className={display ? 'block max-w-full overflow-x-auto overflow-y-hidden py-1' : 'inline'}
      data-math-tex={tex}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

export function MathText({ text }: { text: string }) {
  return <>{splitMath(text).map((part, i) => part.math
    ? <MathFormula key={i} tex={part.text} raw={part.raw} display={part.display} />
    : <Fragment key={i}>{part.text}</Fragment>)}</>
}
