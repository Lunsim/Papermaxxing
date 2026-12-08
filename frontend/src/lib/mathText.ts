export type MathSegment = { text: string; math: boolean; display: boolean; raw: string }

/** Explicit TeX delimiters from arXiv, plus conventional AI math delimiters.
 * Avoid treating pairs of currency prices as inline math. */
export function splitMath(text: string): MathSegment[] {
  const pattern = /\\\(([\s\S]+?)\\\)|\\\[([\s\S]+?)\\\]|(?<!\\)\$\$([\s\S]+?)\$\$|(?<![\\$])\$(?![\s$])([^\n$]+?)(?<![\s\\])\$(?![\d$])/g
  const parts: MathSegment[] = []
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
  const joined: MathSegment[] = []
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

/** Keep the complete formula when the preview limit falls inside it. */
export function shortenMathText(text: string, limit: number): string {
  if (text.length <= limit) return text
  let end = 0
  for (const part of splitMath(text)) {
    end += part.raw.length
    if (end < limit) continue
    const cut = part.math ? end : limit
    return cut >= text.length ? text : text.slice(0, cut).trimEnd() + '…'
  }
  return text
}
