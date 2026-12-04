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
  // arXiv equation tables can split the left side and relation across MathML
  // cells. Join only adjacent display fragments whose next cell starts with a
  // relation, leaving independent equations and intervening prose untouched.
  const joined: Segment[] = []
  for (let i = 0; i < parts.length; i++) {
    const part = { ...parts[i] }
    let merged = false
    while (part.math && part.display) {
      const gap = parts[i + 1]
      const nextIndex = gap && !gap.math && !gap.text.trim() ? i + 2 : i + 1
      const next = parts[nextIndex]
      if (!next?.math || !next.display || !/^\s*(?:\\displaystyle\s*)?(?:=|\\(?:approx|equiv|leq|geq)\b)/u.test(next.text)) break
      part.text += ' ' + next.text
      part.raw += (nextIndex === i + 2 ? gap.raw : '') + next.raw
      i = nextIndex
      merged = true
    }
    const label = parts[i + 1]
    const match = merged && label && !label.math ? /^\s*\(([A-Za-z0-9.]+)\)(?=\s|$)/u.exec(label.text) : null
    if (match && !part.text.includes('\\tag')) {
      part.text += `\\tag{${match[1]}}`
      part.raw += match[0]
      const rest = label.text.slice(match[0].length)
      joined.push(part)
      if (rest) joined.push({ text: rest, raw: rest, math: false, display: false })
      i++
    } else {
      joined.push(part)
    }
  }
  return joined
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
