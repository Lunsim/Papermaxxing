import type { Anchor } from '../../lib/interactions'
import { shortenMathText } from '../../lib/mathText'

/** Anchor a clicked original or generated sentence without needing a DOM text selection. */
export function anchorFromSentence(el: HTMLElement): Anchor | null {
  const ids = el.dataset.sid ? [el.dataset.sid] : (el.dataset.srcs ?? '').split(' ').filter(Boolean)
  const quote = (el.dataset.sentenceText ?? '').replace(/\s+/g, ' ').trim()
  if (!ids.length || !quote) return null
  return { kind: 'sentences', sentence_ids: [...new Set(ids)], quote: shortenMathText(quote, 1000), section_id: null, term: null, note_id: null, figure_id: null, figure_region: null }
}

function selectedText(selection: Selection, range: Range): string {
  const formulaAt = (node: Node) => (node instanceof Element ? node : node.parentElement)?.closest('[data-math-tex]')
  const expanded = range.cloneRange()
  const first = formulaAt(range.startContainer)
  const last = formulaAt(range.endContainer)
  if (first) expanded.setStartBefore(first)
  if (last) expanded.setEndAfter(last)

  const fragment = expanded.cloneContents()
  const formulas = fragment.querySelectorAll<HTMLElement>('[data-math-tex]')
  if (!formulas.length) return selection.toString()

  // A rendered formula contains both accessible and visual text. Copy its TeX once.
  for (const formula of formulas) {
    const tex = formula.dataset.mathTex
    formula.replaceWith(formula.hasAttribute('data-math-display') ? `\\[${tex}\\]` : `\\(${tex}\\)`)
  }
  fragment.querySelectorAll('section, div, p, li, br').forEach((block) => block.before(' '))
  return fragment.textContent ?? ''
}

/** Turn the current DOM selection inside `root` into an Anchor (source sentence ids + quote). */
export function anchorFromSelection(root: HTMLElement): Anchor | null {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null
  const range = sel.getRangeAt(0)
  if (!root.contains(range.commonAncestorContainer)) return null
  const quote = selectedText(sel, range).replace(/\s+/g, ' ').trim()
  if (quote.length < 2) return null
  const ids: string[] = []
  root.querySelectorAll<HTMLElement>('[data-sid], [data-gid]').forEach((el) => {
    if (!range.intersectsNode(el)) return
    const srcs = el.dataset.sid ? [el.dataset.sid] : (el.dataset.srcs ?? '').split(' ').filter(Boolean)
    for (const s of srcs) if (!ids.includes(s)) ids.push(s)
  })
  if (ids.length === 0) return null
  return { kind: 'sentences', sentence_ids: ids, quote: shortenMathText(quote, 1000), section_id: null, term: null, note_id: null, figure_id: null, figure_region: null }
}
