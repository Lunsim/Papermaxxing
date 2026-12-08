import type { ReactNode } from 'react'
import type { Block } from '../../lib/render'
import type { SourceIndex } from './SourceIndex'
import { TermMark } from './TermMark'
import { splitMath } from '../../lib/mathText'
import { MathFormula, MathText } from './MathText'

/** Which hard words to mark in which sentence: the first mention of each term in a section.
 *  Keys are original sentence ids (S…) or AI sentence ids (gid). Pure, so safe to render twice. */
export type TermMarks = Map<string, Set<string>>

export function planTermMarks(blocks: Block[], idx: SourceIndex): TermMarks {
  const marks: TermMarks = new Map()
  if (!idx.terms) return marks
  const seen = new Set<string>()
  const visit = (key: string, text: string) => {
    for (const part of splitMath(text)) {
      if (part.math) continue
      for (const m of part.text.matchAll(idx.terms!.regex)) {
      const t = idx.terms!.bySurface.get(m[0])
      if (!t || seen.has(t.term)) continue
      seen.add(t.term)
      if (!marks.has(key)) marks.set(key, new Set())
        marks.get(key)!.add(t.term)
      }
    }
  }
  for (const b of blocks) {
    if (b.type === 'original' && b.paragraph_id) {
      for (const sid of idx.paragraphs.get(b.paragraph_id)?.sentence_ids ?? []) visit(sid, idx.sentences.get(sid)?.text ?? '')
    } else if (b.type !== 'figure' && b.type !== 'heading') {
      for (const s of b.sentences) visit(s.id, s.text)
    }
  }
  return marks
}

/** Wrap the allowed hard words (first occurrence each) in `text`. */
export function markTerms(text: string, idx: SourceIndex, allowed: Set<string> | undefined): ReactNode {
  if (!idx.terms || !allowed || allowed.size === 0) return <MathText text={text} />
  const { regex, bySurface } = idx.terms
  const done = new Set<string>()
  return splitMath(text).map((part, i) => {
    if (part.math) return <MathFormula key={i} tex={part.text} raw={part.raw} display={part.display} />
    const out: ReactNode[] = []
    let last = 0
    for (const m of part.text.matchAll(regex)) {
      const term = bySurface.get(m[0])
      if (!term || !allowed.has(term.term) || done.has(term.term)) continue
      done.add(term.term)
      out.push(part.text.slice(last, m.index))
      out.push(<TermMark key={m.index} term={term}>{m[0]}</TermMark>)
      last = (m.index ?? 0) + m[0].length
    }
    out.push(part.text.slice(last))
    return <span key={i}>{out}</span>
  })
}
