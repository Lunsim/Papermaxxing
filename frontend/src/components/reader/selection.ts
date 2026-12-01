import type { Anchor } from '../../lib/interactions'

/** Turn the current DOM selection inside `root` into an Anchor (source sentence ids + quote). */
export function anchorFromSelection(root: HTMLElement): Anchor | null {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null
  const range = sel.getRangeAt(0)
  if (!root.contains(range.commonAncestorContainer)) return null
  const quote = sel.toString().replace(/\s+/g, ' ').trim()
  if (quote.length < 2) return null
  const ids: string[] = []
  root.querySelectorAll<HTMLElement>('[data-sid], [data-gid]').forEach((el) => {
    if (!range.intersectsNode(el)) return
    const srcs = el.dataset.sid ? [el.dataset.sid] : (el.dataset.srcs ?? '').split(' ').filter(Boolean)
    for (const s of srcs) if (!ids.includes(s)) ids.push(s)
  })
  if (ids.length === 0) return null
  return { kind: 'sentences', sentence_ids: ids, quote: quote.slice(0, 1000), section_id: null, term: null, note_id: null, figure_id: null }
}
