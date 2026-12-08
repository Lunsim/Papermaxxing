import { Fragment, useMemo } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'

import { shortenMathText, splitMath } from '../../lib/mathText'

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
      data-math-display={display ? '' : undefined}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

export function MathText({ text, limit }: { text: string; limit?: number }) {
  const preview = limit == null ? text : shortenMathText(text, limit)
  return <>{splitMath(preview).map((part, i) => part.math
    ? <MathFormula key={i} tex={part.text} raw={part.raw} display={part.display} />
    : <Fragment key={i}>{part.text}</Fragment>)}</>
}
