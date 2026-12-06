/**
 * Selection toolbar (Figma: Highlight / Note / Explain / Ask, PLAN.md §5.5).
 * Click a sentence or select any text in the paper — original or AI-written —
 * to create an Anchor pointing at the source sentences it covers.
 */
import { readingBounds } from '../../lib/placement'
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { useAddHighlight, useHighlights, useRemoveHighlights, type Anchor } from '../../lib/interactions'
import { plainKey } from '../../lib/shortcuts'
import { anchorFromSelection, anchorFromSentence } from './selection'
import { toast } from '../../lib/toast'
import { useReader } from './ReaderContext'

type Sel = { anchor: Anchor; x: number; top: number; bottom: number; sentence?: HTMLElement }

export function SelectionToolbar({ rootRef }: { rootRef: RefObject<HTMLElement | null> }) {
  const reader = useReader()
  const [sel, setSel] = useState<Sel | null>(null)
  const toolbarRef = useRef<HTMLDivElement>(null)
  const { data: highlights } = useHighlights(reader.readingId)
  const add = useAddHighlight(reader.readingId)
  const remove = useRemoveHighlights(reader.readingId)

  useEffect(() => {
    const root = rootRef.current
    if (!root) return
    let timer: number | undefined
    const dismiss = () => {
      window.clearTimeout(timer)
      setSel(null)
    }
    const interactive = (target: EventTarget | null) =>
      target instanceof Element && !!target.closest('button, a, input, textarea, select, [role="dialog"], [data-selection-toolbar]')
    const onUp = (e: MouseEvent) => {
      if (e.button !== 0 || interactive(e.target)) return
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        const anchor = anchorFromSelection(root)
        if (!anchor) return // a normal click is handled separately, not dismissed here
        const rect = window.getSelection()!.getRangeAt(0).getBoundingClientRect()
        setSel({ anchor, x: rect.left + rect.width / 2, top: rect.top, bottom: rect.bottom })
      }, 10)
    }
    const onClick = (e: MouseEvent) => {
      if (e.button !== 0 || interactive(e.target) || !(e.target instanceof Element)) return
      // Keep a precise drag or double-click selection instead of replacing it with a whole sentence.
      const selection = window.getSelection()
      if (selection && !selection.isCollapsed && selection.toString().trim()) return
      const sentence = e.target.closest<HTMLElement>('[data-sid], [data-gid]')
      if (!sentence || !root.contains(sentence)) return
      const anchor = anchorFromSentence(sentence)
      if (!anchor) return
      window.clearTimeout(timer)
      // A sentence can wrap over several lines. Place the menu by the line actually clicked.
      const rect = Array.from(sentence.getClientRects()).find((r) => e.clientY >= r.top && e.clientY <= r.bottom)
        ?? sentence.getBoundingClientRect()
      setSel({ anchor, x: e.clientX, top: rect.top, bottom: rect.bottom, sentence })
    }
    const onDown = (e: MouseEvent) => {
      if (!(e.target instanceof Element && e.target.closest('[data-selection-toolbar]'))) dismiss()
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') dismiss() }
    root.addEventListener('mouseup', onUp)
    root.addEventListener('click', onClick)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    root.addEventListener('scroll', dismiss, { passive: true, capture: true })
    window.addEventListener('resize', dismiss)
    return () => {
      window.clearTimeout(timer)
      root.removeEventListener('mouseup', onUp)
      root.removeEventListener('click', onClick)
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
      root.removeEventListener('scroll', dismiss, { capture: true })
      window.removeEventListener('resize', dismiss)
    }
  }, [rootRef])

  useEffect(() => {
    if (!sel) return
    const onKey = (e: KeyboardEvent) => {
      if (!plainKey(e)) return
      const k = e.key.toLowerCase()
      const button = document.querySelector<HTMLButtonElement>(`[data-selection-toolbar] [data-key="${k}"]`)
      if (button) {
        e.preventDefault()
        button.click()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [sel])

  // Only the clicked DOM sentence stays grey while the action menu is open.
  // This is separate from a saved yellow highlight, and does not affect other sentences with the same sources.
  useLayoutEffect(() => {
    const sentence = sel?.sentence
    if (!sentence) return
    sentence.setAttribute("data-sentence-selected", "true")
    return () => sentence.removeAttribute("data-sentence-selected")
  }, [sel])

  // Keep the shared toolbar within the viewport, including for sentences near the top edge.
  useLayoutEffect(() => {
    const el = toolbarRef.current
    if (!el || !sel) return
    const { width, height } = el.getBoundingClientRect()
    const { right } = readingBounds() // don't slide under the AI panel
    const left = Math.max(8, Math.min(sel.x - width / 2, right - width - 8))
    const top = sel.top - height - 8 >= 8 ? sel.top - height - 8 : sel.bottom + 8
    el.style.left = `${left}px`
    el.style.top = `${Math.max(8, Math.min(top, window.innerHeight - height - 8))}px`
  })

  if (!sel) return null
  const covering = (highlights ?? []).filter((h) => h.anchor.sentence_ids.some((id) => sel.anchor.sentence_ids.includes(id)))
  const allHighlighted = sel.anchor.sentence_ids.every((id) => reader.highlighted.has(id))
  const done = () => {
    window.getSelection()?.removeAllRanges()
    setSel(null)
  }

  const btn = 'px-3 py-1.5 hover:bg-surface border-r border-line last:border-r-0'
  return (
    <div
      ref={toolbarRef}
      data-selection-toolbar
      role="toolbar"
      aria-label="Selection actions"
      className="pop fixed z-40 flex max-w-[calc(100vw-16px)] flex-wrap text-xs"
    >
      {allHighlighted && covering.length ? (
        <button
          className={btn}
          data-key="h"
          title="Remove highlight (H)"
          onClick={() => {
            remove.mutate(covering.map((h) => h.id), { onSuccess: () => toast('Highlight removed') })
            done()
          }}
        >
          Unhighlight
        </button>
      ) : (
        <button
          className={btn}
          data-key="h"
          title="Highlight (H)"
          onClick={() => {
            add.mutate(sel.anchor, { onSuccess: () => toast('Highlighted') })
            done()
          }}
        >
          Highlight
        </button>
      )}
      <button className={btn} data-key="n" title="Note (N)" onClick={() => (reader.openNote(sel.anchor), done())}>
        Note
      </button>
      {reader.aiOn && (
        <>
          <button className={btn} data-key="e" title="Explain (E)" onClick={() => (reader.openExplain(sel.anchor), done())}>
            Explain
          </button>
          <button className={btn} data-key="a" title="Ask (A)" onClick={() => (reader.openAsk(sel.anchor), done())}>
            Ask
          </button>
        </>
      )}
    </div>
  )
}
