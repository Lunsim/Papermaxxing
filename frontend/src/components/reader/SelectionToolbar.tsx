/**
 * Selection toolbar (Figma: Highlight / Note / Explain / Ask, PLAN.md §5.5).
 * Select any text in the paper — original or AI-written — and it becomes an Anchor
 * pointing at the source sentences it covers.
 */
import { useEffect, useState, type RefObject } from 'react'
import { useAddHighlight, useHighlights, useRemoveHighlights, type Anchor } from '../../lib/interactions'
import { plainKey } from '../../lib/shortcuts'
import { anchorFromSelection } from './selection'
import { toast } from '../../lib/toast'
import { useReader } from './ReaderContext'

type Sel = { anchor: Anchor; x: number; y: number; words: number }

export function SelectionToolbar({ rootRef }: { rootRef: RefObject<HTMLElement | null> }) {
  const reader = useReader()
  const [sel, setSel] = useState<Sel | null>(null)
  const { data: highlights } = useHighlights(reader.readingId)
  const add = useAddHighlight(reader.readingId)
  const remove = useRemoveHighlights(reader.readingId)

  useEffect(() => {
    const root = rootRef.current
    if (!root) return
    const onUp = () =>
      setTimeout(() => {
        const anchor = anchorFromSelection(root)
        if (!anchor) return setSel(null)
        const rect = window.getSelection()!.getRangeAt(0).getBoundingClientRect()
        setSel({ anchor, x: rect.left + rect.width / 2, y: rect.top, words: anchor.quote.split(' ').length })
      }, 10)
    const onDown = (e: MouseEvent) => {
      if (!(e.target as HTMLElement).closest('[data-selection-toolbar]')) setSel(null)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setSel(null)
    const onScroll = () => setSel(null)
    root.addEventListener('mouseup', onUp)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    root.addEventListener('scroll', onScroll, { passive: true, capture: true })
    return () => {
      root.removeEventListener('mouseup', onUp)
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
      root.removeEventListener('scroll', onScroll, { capture: true })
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
      data-selection-toolbar
      role="toolbar"
      aria-label="Selection actions"
      className="pop fixed z-40 flex -translate-x-1/2 -translate-y-full text-xs"
      style={{ left: sel.x, top: sel.y - 8 }}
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
          Unhighlight <Kbd>H</Kbd>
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
          Highlight <Kbd>H</Kbd>
        </button>
      )}
      <button className={btn} data-key="n" title="Note (N)" onClick={() => (reader.openNote(sel.anchor), done())}>
        Note <Kbd>N</Kbd>
      </button>
      {reader.aiOn && (
        <>
          <button className={btn} data-key="e" title="Explain (E)" onClick={() => (reader.openExplain(sel.anchor), done())}>
            Explain <Kbd>E</Kbd>
          </button>
          <button className={btn} data-key="a" title="Ask (A)" onClick={() => (reader.openAsk(sel.anchor), done())}>
            Ask <Kbd>A</Kbd>
          </button>
        </>
      )}
    </div>
  )
}

function Kbd({ children }: { children: string }) {
  return (
    <kbd aria-hidden className="ml-1 font-mono text-[11px] text-muted">
      {children}
    </kbd>
  )
}
