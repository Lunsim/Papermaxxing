import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { sendFeedback, useAddNote, useDefinition } from '../../lib/interactions'
import type { Term } from '../../lib/render'
import { placePopup } from '../../lib/placement'
import { toast } from '../../lib/toast'
import { useReaderOptional } from './ReaderContext'

const REASONS = [
  { value: 'too_technical', label: 'Too technical', level: 'new' },
  { value: 'too_basic', label: 'Too basic', level: 'expert' },
  { value: 'wrong', label: 'Seems wrong', level: null },
  { value: 'not_what_i_meant', label: 'Not what I meant', level: null },
] as const

/**
 * Hard word + Definition popover (Figma, PLAN.md §5.5 / §6.6): short in-paper definition,
 * "Explain more" (level-appropriate, cached), "Was this explanation helpful to you?" feedback
 * (a 👎 with "too technical/basic" re-explains at another level), Ask AI and Save to notes.
 */
export function TermMark({ term, children }: { term: Term; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [open])

  return (
    <span ref={ref} className="relative">
      <button
        type="button"
        data-term={term.term}
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="cursor-pointer border-b border-dashed border-line text-left leading-[inherit] hover:bg-[var(--hl-note)]"
      >
        {children}
      </button>
      {open && <DefinitionCard term={term} anchorRef={ref} onClose={() => setOpen(false)} />}
    </span>
  )
}

function DefinitionCard({ term, anchorRef, onClose }: { term: Term; anchorRef: RefObject<HTMLSpanElement | null>; onClose: () => void }) {
  const cardRef = useRef<HTMLSpanElement>(null)
  // Fixed position inside the reading area: flips left / above when there's no room (never under the AI panel).
  useLayoutEffect(() => {
    const place = () => {
      const card = cardRef.current
      const word = anchorRef.current?.querySelector('button') ?? anchorRef.current
      if (!card || !word) return
      const { left, top } = placePopup(word.getBoundingClientRect(), card.offsetWidth, card.offsetHeight)
      card.style.left = `${left}px`
      card.style.top = `${top}px`
      card.style.visibility = 'visible'
    }
    place()
    const ro = new ResizeObserver(place) // content grows (re-written definition, feedback reasons)
    if (cardRef.current) ro.observe(cardRef.current)
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      ro.disconnect()
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [anchorRef])
  const reader = useReaderOptional()
  const [vote, setVote] = useState<'helpful' | 'not_helpful' | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  const [level, setLevel] = useState<'new' | 'expert' | null>(null)
  const relevel = useDefinition(reader?.readingId ?? 0, term.term, reader ? level : null, term.short_def, reason)
  const addNote = useAddNote(reader?.readingId ?? 0)
  const text = relevel.data?.definition ?? term.short_def
  const termAnchor = { kind: 'term' as const, term: term.term, quote: term.term, sentence_ids: term.first_sentence_id ? [term.first_sentence_id] : [], section_id: null, note_id: null, figure_id: null, figure_region: null }

  const giveFeedback = (value: 'helpful' | 'not_helpful', why: string | null = null) => {
    setVote(value)
    setReason(why)
    if (value === 'helpful' || why) sendFeedback({ target_type: 'definition', target_id: term.term, value, reason: why, reading_id: reader?.readingId ?? null })
    const r = REASONS.find((x) => x.value === why)
    if (r?.level) setLevel(r.level) // re-write the definition at an easier / harder level
  }
  const thumb = (active: boolean) => `border border-line px-1.5 py-0.5 text-base leading-none ${active ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'}`

  return (
    <span ref={cardRef} role="dialog" aria-label={`Definition: ${term.term}`} style={{ visibility: 'hidden' }} className="pop fixed left-0 top-0 z-30 block max-h-[70vh] w-[22rem] max-w-[calc(100vw-16px)] overflow-y-auto text-left indent-0 text-sm font-normal not-italic leading-snug">
      <span className="flex items-center border-b border-line px-4 py-2">
        <b className="flex-1">Definition</b>
        <button type="button" aria-label="Close" onClick={onClose} className="px-1 text-base hover:opacity-60">
          ✕
        </button>
      </span>
      <span className="block px-4 pb-3 pt-3">
        <span className="mb-2.5 block border-l-[3px] border-line pl-2 font-bold">{term.term}</span>
        <span className="block border border-line px-3 py-2.5 text-sm leading-relaxed">
          {relevel.isFetching ? <span className="animate-pulse hint">✦ Rewriting it {level === 'new' ? 'more simply' : 'more technically'}…</span> : text}
        </span>
        {relevel.isError && <span className="mt-1 block text-xs text-danger">{(relevel.error as Error).message}</span>}
        <span className="mt-3 block">
          <span className="mb-1 block text-xs text-muted">Was this definition helpful?</span>
          <span className="flex items-center gap-1.5">
            <button type="button" aria-pressed={vote === 'helpful'} aria-label="Helpful" title="This explanation was helpful to me" className={thumb(vote === 'helpful')} onClick={() => giveFeedback('helpful')}>
              👍
            </button>
            <button type="button" aria-pressed={vote === 'not_helpful'} aria-label="Not helpful" title="This explanation wasn't helpful to me" className={thumb(vote === 'not_helpful')} onClick={() => giveFeedback('not_helpful')}>
              👎
            </button>
            <span className="ml-auto flex gap-1.5">
              {reader?.aiOn && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    onClose()
                    reader.openAsk(termAnchor)
                  }}
                >
                  Ask AI
                </button>
              )}
              {reader && (
                <button
                  type="button"
                  className="btn-primary btn-sm"
                  onClick={() => addNote.mutate({ anchor: termAnchor, label: 'key_idea', body: `${term.term}: ${text}`, origin: 'definition' }, { onSuccess: () => toast('Saved to notes') })}
                >
                  Save to notes
                </button>
              )}
            </span>
          </span>
        </span>
        {vote === 'not_helpful' && !reason && (
          <span className="mt-2 block">
            <span className="mb-1 block text-xs text-muted">What was wrong with it?</span>
            <span className="flex flex-wrap gap-1">
              {REASONS.map((r) => (
                <button key={r.value} type="button" className="chip px-2 py-0.5 text-xs" onClick={() => giveFeedback('not_helpful', r.value)}>
                  {r.label}
                </button>
              ))}
            </span>
          </span>
        )}
        {(vote === 'helpful' || reason) && <span className="mt-1.5 block text-xs text-muted">Thanks — noted that this {vote === 'helpful' ? 'helped' : "didn't help"} you.</span>}
        {reader?.aiOn && (
          <button
            type="button"
            className="mt-2 block text-xs text-muted underline-offset-2 hover:underline"
            onClick={() => {
              onClose()
              reader.openExplain(termAnchor)
            }}
          >
            Explain more →
          </button>
        )}
      </span>
    </span>
  )
}
